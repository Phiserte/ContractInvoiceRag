"""Contracts waiting for review, and saving the approved ones.

A proposal stays in contract_proposals. Audits only see documents, rates and contract_chunks,
which are written when a person approves.
"""
import json

from contract_checker import document_log
from contract_checker.database import query, write

SCHEMA = """CREATE TABLE IF NOT EXISTS contract_proposals(
  doc_id TEXT PRIMARY KEY, filename TEXT NOT NULL, status TEXT NOT NULL, pages TEXT NOT NULL, proposal TEXT)"""


def add_upload(doc_id: str, filename: str, pages: list[str]):
    """Keep the text of an uploaded contract. An approved contract is never replaced."""
    write([(SCHEMA, ())])
    if query("SELECT 1 FROM documents WHERE doc_id=?", (doc_id,)):
        raise ValueError(f"{doc_id} is already an approved document")
    write([("DELETE FROM contract_proposals WHERE doc_id=?", (doc_id,)),
           ("INSERT INTO contract_proposals VALUES(?,?,?,?,?)",
            (doc_id, filename, "extracting", json.dumps(pages), None))])


def get(doc_id: str) -> dict:
    found = query("SELECT * FROM contract_proposals WHERE doc_id=?", (doc_id,))
    if not found:
        raise ValueError(f"no upload called {doc_id!r}")
    row = found[0]
    return {**row, "pages": json.loads(row["pages"]), "proposal": json.loads(row["proposal"] or "null")}


def save_proposal(doc_id: str, proposal: dict):
    write([("UPDATE contract_proposals SET proposal=?, status=? WHERE doc_id=?",
            (json.dumps(proposal), "waiting_for_review", doc_id))])


def approve(doc_id: str) -> dict:
    """Save the contract, its rates and its search index in one transaction."""
    from contract_checker.retrieval.chunker import chunk_contract
    from contract_checker.retrieval.index import embed
    from contract_checker.database import is_postgres

    item = get(doc_id)
    if item["status"] != "waiting_for_review":
        raise ValueError(f"{doc_id} is {item['status']}, not waiting for review")
    p, pages = item["proposal"], item["pages"]
    chunks = chunk_contract(doc_id, list(enumerate(pages, 1)))
    vectors = embed([c.text for c in chunks])
    first = query("SELECT COALESCE(MAX(chunk_id), 0) AS n FROM contract_chunks")[0]["n"] + 1
    statements = [("INSERT INTO documents VALUES(?,?,?,?,?,?,?,?)",
                   (doc_id, "contract", item["filename"], p["provider"], p["customer"], p["start_date"],
                    len(pages), 0))]
    statements += [("INSERT INTO pages VALUES(?,?,?)", (doc_id, n, text)) for n, text in enumerate(pages, 1)]
    for chunk_id, (c, v) in enumerate(zip(chunks, vectors), first):
        statements.append(("INSERT INTO contract_chunks(chunk_id,doc_id,page_no,section_hint,text,is_amendment,"
                           "effective_date,embedding) VALUES(?,?,?,?,?,?,?,?)",
                           (chunk_id, doc_id, c.page, c.section_hint, c.text, 0, None, v.tobytes())))
        if not is_postgres():
            statements.append(("INSERT INTO contract_chunks_fts(rowid,text) VALUES(?,?)", (chunk_id, c.text)))
    statements += [("INSERT INTO rates VALUES(?,?,?,?,?,?,?,?,?)",
                    (doc_id, r["item_code"], r["description"], r["unit"], r["amount"],
                     r["valid_from"], r["valid_to"], doc_id, r["page"])) for r in p["rates"]]
    statements.append(("UPDATE contract_proposals SET status=? WHERE doc_id=?", ("approved", doc_id)))
    write(statements + document_log.approval(doc_id, "contract", p.get("sha256", "")))
    return {"rates": len(p["rates"]), "chunks": len(chunks), "pages": len(pages)}
