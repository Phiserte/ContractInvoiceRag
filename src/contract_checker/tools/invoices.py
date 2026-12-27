"""Invoice lookup and history. Money is returned in dollars, as strings."""
import calendar
import re
from datetime import date
from decimal import Decimal

from contract_checker.tools.db import query

# An invoice belongs to the contract whose two parties are its seller and buyer.
CONTRACT_OF = """(SELECT doc_id FROM documents d WHERE d.kind='contract'
                  AND d.party_a=i.seller AND d.party_b=i.buyer)"""


def dollars(cents) -> str:
    return f"{(Decimal(str(cents)) / 100).normalize():f}"


def month_end(month: str) -> str:
    """The last day of YYYY-MM."""
    year, number = map(int, month.split("-"))
    return date(year, number, calendar.monthrange(year, number)[1]).isoformat()


# Figures printed above or below the line table that the quantity rules depend on.
STATED_RE = re.compile(r"^(Cards enrolled or active|SecureCode authentication attempts|After-hours support elected"
                       r"|Change request items submitted|Internal labour hours to date|Third-party invoice)\b")


def stated_figures(doc_id: str) -> list[str]:
    pages = query("SELECT text FROM pages WHERE doc_id=? ORDER BY page_no", (doc_id,))
    lines = [line.strip() for p in pages for line in p["text"].splitlines() if line.strip()]
    return [line for line in lines if STATED_RE.match(line)] or lines  # unknown layout: give the whole text


def get_invoice(invoice_id: str) -> dict:
    """One invoice with its lines and the contract it belongs to."""
    found = query(f"SELECT i.*, {CONTRACT_OF} AS contract_id FROM invoices i WHERE invoice_id=?", (invoice_id,))
    if not found:
        raise ValueError(f"unknown invoice_id: {invoice_id!r}")
    i = found[0]
    lines = query("SELECT line_no, code, description, qty, unit_price_cents, amount_cents "
                  "FROM invoice_lines WHERE invoice_id=? ORDER BY line_no", (invoice_id,))
    return {
        "invoice_id": i["invoice_id"], "contract_id": i["contract_id"], "seller": i["seller"],
        "buyer": i["buyer"], "invoice_date": i["invoice_date"], "due_date": i["due_date"],
        "service_month": i["service_month"], "subtotal": dollars(i["subtotal_cents"]),
        "tax": dollars(i["tax_cents"]), "total": dollars(i["printed_total_cents"]),
        "stated_on_invoice": stated_figures(i["doc_id"]),
        "lines": [{"line_no": l["line_no"], "code": l["code"], "description": l["description"], "qty": l["qty"],
                   "unit_price": dollars(l["unit_price_cents"]), "amount": dollars(l["amount_cents"])}
                  for l in lines],
    }


def line_history(invoice_id: str, code: str) -> list[dict]:
    """Lines with this code on EARLIER invoices of the same contract, oldest first.

    "Earlier" means an earlier invoice date (invoice id breaks ties).
    """
    current = get_invoice(invoice_id)
    rows = query(
        f"""SELECT i.invoice_id, i.invoice_date, i.service_month, l.line_no, l.description, l.qty,
                   l.unit_price_cents, l.amount_cents
            FROM invoices i JOIN invoice_lines l USING(invoice_id)
            WHERE {CONTRACT_OF}=? AND l.code=? AND (i.invoice_date, i.invoice_id) < (?, ?)
            ORDER BY i.invoice_date, i.invoice_id, l.line_no""",
        (current["contract_id"], code, current["invoice_date"], invoice_id))
    for r in rows:
        r["unit_price"] = dollars(r.pop("unit_price_cents"))
        r["amount"] = dollars(r.pop("amount_cents"))
    return rows


def same_month_invoices(invoice_id: str) -> list[str]:
    """Earlier invoices of the same contract for the same service month (possible double billing)."""
    current = get_invoice(invoice_id)
    rows = query(
        f"""SELECT i.invoice_id FROM invoices i WHERE {CONTRACT_OF}=? AND i.service_month=?
            AND (i.invoice_date, i.invoice_id) < (?, ?) ORDER BY i.invoice_date, i.invoice_id""",
        (current["contract_id"], current["service_month"], current["invoice_date"], invoice_id))
    return [r["invoice_id"] for r in rows]
