"""Save amendments and invoices, adding to what is there. Also remember which files were ingested."""
import re
from datetime import date, timedelta

from contract_checker.database import is_postgres, query, write

SCHEMA = """CREATE TABLE IF NOT EXISTS ingested_files(
  sha256 TEXT PRIMARY KEY, filename TEXT NOT NULL, kind TEXT NOT NULL, ref TEXT NOT NULL)"""


def already(sha256: str) -> dict | None:
    write([(SCHEMA, ())])
    found = query("SELECT * FROM ingested_files WHERE sha256=?", (sha256,))
    return found[0] if found else None


def record(sha256: str, filename: str, kind: str, ref: str):
    write([(SCHEMA, ()), ("INSERT INTO ingested_files VALUES(?,?,?,?)", (sha256, filename, kind, ref))])


def contracts() -> list[dict]:
    rows = query("SELECT doc_id, party_a, party_b FROM documents WHERE kind='contract' ORDER BY doc_id")
    return [{"contract_id": r["doc_id"], "provider": r["party_a"], "customer": r["party_b"],
             "codes": [x["item_code"] for x in query(
                 "SELECT DISTINCT item_code FROM rates WHERE contract_id=? ORDER BY item_code", (r["doc_id"],))]}
            for r in rows]


def same_party(a: str, b: str) -> bool:
    def plain(s):
        s = re.sub(r"\(.*?\)", " ", s.lower())
        words = re.findall(r"[a-z0-9]+", s)
        return [w for w in words if w not in ("inc", "llc", "ltd", "corp", "corporation", "co", "company", "plc")]
    return plain(a) == plain(b) != []


def matching_contracts(seller: str, buyer: str) -> list[str]:
    return [c["contract_id"] for c in contracts()
            if same_party(c["provider"], seller) and same_party(c["customer"], buyer)]


def invoice_exists(number: str) -> bool:
    return bool(query("SELECT 1 FROM invoices WHERE invoice_id=?", (number,)))


def add_invoice(invoice: dict, contract_id: str, filename: str, pages: list[str]):
    """Stored under the contract's party names, which is how audits find the contract."""
    c = next(c for c in contracts() if c["contract_id"] == contract_id)
    number, doc_id = invoice["number"], "INV:" + invoice["number"]
    cents = lambda v: round(v * 100)
    statements = [("INSERT INTO documents VALUES(?,?,?,?,?,?,?,?)",
                   (doc_id, "invoice", filename, c["provider"], c["customer"], invoice["invoice_date"], len(pages), 0))]
    statements += [("INSERT INTO pages VALUES(?,?,?)", (doc_id, n, t)) for n, t in enumerate(pages, 1)]
    statements.append((
        "INSERT INTO invoices(invoice_id,contract_id_hint,seller,buyer,invoice_date,due_date,service_month,"
        "printed_total_cents,filename,subtotal_cents,tax_cents,page_count,doc_id) "
        "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (number, None, c["provider"], c["customer"], invoice["invoice_date"], invoice["due_date"],
         invoice["service_month"], cents(invoice["total"]), filename, cents(invoice["subtotal"]),
         cents(invoice["tax"]), len(pages), doc_id)))
    statements += [("INSERT INTO invoice_lines VALUES(?,?,?,?,?,?,?)",
                    (number, n, l["code"], l["description"], l["quantity"], l["unit_price"] * 100,
                     cents(l["amount"]))) for n, l in enumerate(invoice["lines"], 1)]
    write(statements)


def add_amendment(doc_id: str, amendment: dict, filename: str, pages: list[str]):
    """New prices apply from the effective date; the old rows end the day before."""
    from contract_checker.retrieval.chunker import chunk_amendment
    from contract_checker.retrieval.index import embed

    contract_id, effective = amendment["contract_id"], amendment["effective_date"]
    before = (date.fromisoformat(effective) - timedelta(days=1)).isoformat()
    c = next(c for c in contracts() if c["contract_id"] == contract_id)
    chunks = chunk_amendment(doc_id, list(enumerate(pages, 1)), effective)
    vectors = embed([x.text for x in chunks])
    first = query("SELECT COALESCE(MAX(chunk_id), 0) AS n FROM contract_chunks")[0]["n"] + 1
    statements = [("INSERT INTO documents VALUES(?,?,?,?,?,?,?,?)",
                   (doc_id, "amendment", filename, c["provider"], c["customer"], effective, len(pages), 0))]
    statements += [("INSERT INTO pages VALUES(?,?,?)", (doc_id, n, t)) for n, t in enumerate(pages, 1)]
    statements.append(("INSERT INTO amendments VALUES(?,?,?,?,?)",
                       (doc_id, contract_id, effective, amendment["summary"][:600], doc_id)))
    for chunk_id, (x, v) in enumerate(zip(chunks, vectors), first):
        statements.append(("INSERT INTO contract_chunks(chunk_id,doc_id,page_no,section_hint,text,is_amendment,"
                           "effective_date,embedding) VALUES(?,?,?,?,?,?,?,?)",
                           (chunk_id, doc_id, x.page, x.section_hint, x.text, 1, effective, v.tobytes())))
        if not is_postgres():
            statements.append(("INSERT INTO contract_chunks_fts(rowid,text) VALUES(?,?)", (chunk_id, x.text)))
    changed = {r["item_code"] for r in amendment["rates"]} | set(amendment["ended_codes"])
    for code in sorted(changed):
        statements.append(("DELETE FROM rates WHERE contract_id=? AND item_code=? AND valid_from>=?",
                           (contract_id, code, effective)))
        statements.append(("UPDATE rates SET valid_to=? WHERE contract_id=? AND item_code=? AND valid_to>=?",
                           (before, contract_id, code, effective)))
    statements += [("INSERT INTO rates VALUES(?,?,?,?,?,?,?,?,?)",
                    (contract_id, r["item_code"], r["description"], r["unit"], r["amount"],
                     max(r["valid_from"], effective), r["valid_to"], doc_id, r["page"])) for r in amendment["rates"]]
    write(statements)
