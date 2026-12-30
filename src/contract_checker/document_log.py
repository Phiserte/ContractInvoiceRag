"""Who approved each document, and how to take one out again.

Every document added after approval is logged with its file hash, approver and time. An amendment also
keeps the rate rows it replaced, so revoking it puts them back.
"""
import getpass
import json
import os
from datetime import datetime, timezone

from contract_checker import results
from contract_checker.database import is_postgres, query, write
from contract_checker.observability import event

SCHEMA = (
    """CREATE TABLE IF NOT EXISTS document_log(
      doc_id TEXT NOT NULL, kind TEXT NOT NULL, sha256 TEXT NOT NULL, approved_by TEXT NOT NULL,
      approved_at TEXT NOT NULL, revoked_by TEXT, revoked_at TEXT)""",
    """CREATE TABLE IF NOT EXISTS replaced_rates(
      doc_id TEXT NOT NULL, contract_id TEXT NOT NULL, item_code TEXT NOT NULL, rates TEXT NOT NULL,
      applied_at TEXT NOT NULL)""",
)
RATE_COLUMNS = ("contract_id", "item_code", "description", "unit", "amount", "valid_from", "valid_to",
                "source_doc", "source_page")


def ensure_tables():
    write([(s, ()) for s in SCHEMA])


def person() -> str:
    """There is no login yet, so this is the operating system user unless APPROVER is set."""
    return os.getenv("APPROVER") or getpass.getuser()


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def approval(doc_id: str, kind: str, sha256: str) -> list[tuple[str, tuple]]:
    """Statements to run in the same transaction that adds the document."""
    return [*((s, ()) for s in SCHEMA),
            ("INSERT INTO document_log VALUES(?,?,?,?,?,?,?)",
             (doc_id, kind, sha256, person(), now(), None, None))]


def replaced(doc_id: str, contract_id: str, codes: list[str]) -> list[tuple[str, tuple]]:
    """Statements that keep the current rate rows of these codes."""
    at = now()
    return [("INSERT INTO replaced_rates VALUES(?,?,?,?,?)",
             (doc_id, contract_id, code, json.dumps(query(
                 f"SELECT {', '.join(RATE_COLUMNS)} FROM rates WHERE contract_id=? AND item_code=?",
                 (contract_id, code))), at)) for code in codes]


def revoke(doc_id: str) -> str:
    """Remove a document, its search text and its rates. All in one transaction."""
    # Imported here: both modules import this one.
    from contract_checker.ingest.store import SCHEMA as INGESTED
    from contract_checker.onboarding.store import SCHEMA as PROPOSALS
    ensure_tables()
    write([(INGESTED, ()), (PROPOSALS, ()), (results.SCHEMA, ())])
    found = query("SELECT * FROM document_log WHERE doc_id=? AND revoked_at IS NULL", (doc_id,))
    if not found:
        raise ValueError(f"{doc_id} has no approval record here (unknown, built in, or already revoked)")
    kind = found[0]["kind"]
    statements = []
    if kind == "contract":
        if later := query("SELECT doc_id FROM amendments WHERE contract_id=?", (doc_id,)):
            raise ValueError(f"revoke its amendments first: {', '.join(r['doc_id'] for r in later)}")
        statements.append(("DELETE FROM rates WHERE contract_id=?", (doc_id,)))
        statements.append(("DELETE FROM contract_proposals WHERE doc_id=?", (doc_id,)))
    if kind == "amendment":
        for row in query("SELECT * FROM replaced_rates WHERE doc_id=?", (doc_id,)):
            key = (row["contract_id"], row["item_code"])
            if later := query("SELECT doc_id FROM replaced_rates WHERE contract_id=? AND item_code=? "
                              "AND applied_at>?", (*key, row["applied_at"])):
                raise ValueError(f"revoke {later[0]['doc_id']} first: it changed {key[1]} afterwards")
            statements.append(("DELETE FROM rates WHERE contract_id=? AND item_code=?", key))
            statements += [(f"INSERT INTO rates VALUES({','.join('?' * len(RATE_COLUMNS))})",
                            tuple(r[c] for c in RATE_COLUMNS)) for r in json.loads(row["rates"])]
        statements.append(("DELETE FROM replaced_rates WHERE doc_id=?", (doc_id,)))
        statements.append(("DELETE FROM amendments WHERE amendment_id=?", (doc_id,)))
    if not is_postgres():  # the keyword index is told the old text before the chunk goes
        statements += [("INSERT INTO contract_chunks_fts(contract_chunks_fts,rowid,text) VALUES('delete',?,?)",
                        (r["chunk_id"], r["text"]))
                       for r in query("SELECT chunk_id, text FROM contract_chunks WHERE doc_id=?", (doc_id,))]
    stale = []  # saved verdicts that relied on this document
    if kind == "invoice":
        number = doc_id.removeprefix("INV:")
        statements.append(("DELETE FROM invoice_lines WHERE invoice_id=?", (number,)))
        statements.append(("DELETE FROM invoices WHERE invoice_id=?", (number,)))
        stale = [number]
    else:
        contract = doc_id if kind == "contract" else query(
            "SELECT contract_id FROM amendments WHERE amendment_id=?", (doc_id,))[0]["contract_id"]
        stale = [r["invoice_id"] for r in query(
            "SELECT i.invoice_id FROM invoices i JOIN documents d ON d.kind='contract' AND d.doc_id=? "
            "AND d.party_a=i.seller AND d.party_b=i.buyer", (contract,))]
    statements += [("DELETE FROM audit_results WHERE invoice_id=?", (i,)) for i in stale]
    for table in ("contract_chunks", "pages", "documents"):
        statements.append((f"DELETE FROM {table} WHERE doc_id=?", (doc_id,)))
    ref = doc_id.removeprefix("INV:")
    statements.append(("DELETE FROM ingested_files WHERE ref=? AND kind=?", (ref, kind)))
    statements.append(("UPDATE document_log SET revoked_by=?, revoked_at=? WHERE doc_id=? AND revoked_at IS NULL",
                       (person(), now(), doc_id)))
    write(statements)
    event("document.revoked", doc_id=doc_id, kind=kind, by=person())
    cleared = f"; {len(stale)} saved audit results cleared" if stale and kind != "invoice" else ""
    return f"{doc_id} ({kind}) revoked{cleared}"
