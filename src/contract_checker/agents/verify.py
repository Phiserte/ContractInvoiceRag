"""Check the auditor's "correct" lines against the database, by code alone.

A line billed at nothing cannot overcharge, so it needs no rate. A pass-through line passes if the
invoice quotes a third-party invoice for the same amount; that rests on the supplier's own word.

A check can only turn "correct" into "needs_review", never the reverse. It cannot tell whether the
right rate was picked among rows with the same price, or whether a quantity is justified.
"""
import re
from datetime import date
from decimal import Decimal

from contract_checker.agents.schemas import AuditReport
from contract_checker.database import write
from contract_checker.observability import event
from contract_checker.onboarding import store as proposals
from contract_checker.tools.invoices import get_invoice, month_end, same_month_invoices
from contract_checker.tools.rates import contract_rates

CENT = Decimal("0.01")
HALF_CENT = Decimal("0.005")
SAME_PRICE = Decimal("0.000001")  # unit prices are stored as floating-point cents


def number(value) -> Decimal:
    return Decimal(str(value))


def same_line(line: dict) -> tuple:
    """What makes two billed lines the same. Not the code: L1, L2 are only positions."""
    return " ".join(line["description"].split()).lower(), number(line["qty"]), number(line["amount"])


def approved_terms(contract_id: str) -> dict:
    """What was approved for this contract. Empty if it was not onboarded here."""
    write([(proposals.SCHEMA, ())])
    try:
        item = proposals.get(contract_id)
    except ValueError:
        return {}
    return item["proposal"] if item["status"] == "approved" else {}


def outside_term(invoice: dict, terms: dict) -> str | None:
    if not terms:
        return None
    start, end = terms["start_date"], terms["end_date"]
    month = invoice["service_month"]
    if month_end(month) < start or f"{month}-01" > end:
        return f"service month {month} is outside the first term, {start} to {end}"
    return None


def total_problems(invoice: dict) -> list[str]:
    found = []
    lines = sum((number(l["amount"]) for l in invoice["lines"]), Decimal(0))
    if abs(lines - number(invoice["subtotal"])) > HALF_CENT:
        found.append("the lines do not add up to the subtotal")
    if abs(number(invoice["subtotal"]) + number(invoice["tax"]) - number(invoice["total"])) > HALF_CENT:
        found.append("subtotal plus tax is not the total")
    return found


def due_too_early(invoice: dict, terms: dict) -> str | None:
    term = terms.get("payment_term")
    if not term:
        return None
    given = (date.fromisoformat(invoice["due_date"]) - date.fromisoformat(invoice["invoice_date"])).days
    if given < term["days"]:
        return f"payment is asked in {given} days, but the contract allows {term['days']}"
    return None


def quoted_costs(invoice: dict) -> list[Decimal]:
    """The third-party amounts the invoice says it passes on."""
    return [number(amount.replace(",", "")) for text in invoice["stated_on_invoice"]
            if text.startswith("Third-party invoice") for amount in re.findall(r"\$\s*([\d,]+(?:\.\d+)?)", text)]


def line_problems(line: dict, rate_code: str | None, rates: list[dict], earlier: dict,
                  costs: list[Decimal]) -> list[str]:
    found = []
    price = number(line["unit_price"])
    if abs(number(line["qty"]) * price - number(line["amount"])) > CENT:
        found.append("quantity times unit price is not the amount")
    code = rate_code or line["code"]
    priced = any(r["item_code"] == code and abs(number(r["amount"]) - price) <= SAME_PRICE for r in rates)
    if number(line["amount"]) != 0 and not priced:
        if not any(r["item_code"] == code for r in rates) and number(line["amount"]) in costs:
            costs.remove(number(line["amount"]))  # one quoted invoice covers one line
        else:
            found.append(f"no rate {code!r} in force that month has the unit price {line['unit_price']}")
    if other := earlier.get(same_line(line)):
        found.append(f"the same line was billed on {other} for this month")
    return found


def verify(invoice_id: str, report: AuditReport) -> AuditReport:
    """The report with unproven "correct" lines and verdict turned into needs_review."""
    invoice = get_invoice(invoice_id)  # the billed figures come from here, not from the model
    billed = {l["line_no"]: l for l in invoice["lines"]}
    rates = contract_rates(invoice["contract_id"], invoice["service_month"])
    earlier = {same_line(l): other for other in same_month_invoices(invoice_id)
               for l in get_invoice(other)["lines"]}
    terms = approved_terms(invoice["contract_id"])
    term = outside_term(invoice, terms)
    totals = total_problems(invoice)
    if due := due_too_early(invoice, terms):
        totals.append(due)
    problems = list(totals)

    costs = quoted_costs(invoice)
    lines = []
    for finding in report.lines:
        if finding.status == "correct":
            found = line_problems(billed[finding.line_no], finding.rate_code, rates, earlier, costs)
            if term:
                found.append(term)
            if found:
                why = "; ".join(found)
                problems.append(f"line {finding.line_no}: {why}")
                finding = finding.model_copy(update={"status": "needs_review",
                                                     "reason": f"{finding.reason} Code check: {why}."})
        lines.append(finding)

    if not problems:
        return report
    event("guardrail.downgraded", invoice_id=invoice_id, problems=problems)
    verdict = "needs_review" if report.verdict == "correct" else report.verdict
    # Invoice-level problems first: line problems are already in each line's reason.
    note = "; ".join(totals) or "some lines could not be confirmed"
    return report.model_copy(update={"verdict": verdict, "lines": lines,
                                     "summary": f"Code check: {note}. {report.summary}"})
