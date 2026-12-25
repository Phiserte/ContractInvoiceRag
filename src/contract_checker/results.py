"""Saved audit results, so they survive restarts and can be asked about."""
import json
from datetime import datetime, timezone

from contract_checker.database import query, write

SCHEMA = """CREATE TABLE IF NOT EXISTS audit_results(
  invoice_id TEXT PRIMARY KEY, audited_at TEXT NOT NULL, verdict TEXT NOT NULL, report TEXT NOT NULL)"""


def save(report: dict):
    """A failed audit is not saved, so it is run again next time."""
    if report["summary"].startswith("Audit failed"):
        return
    write([(SCHEMA, ()),
           ("DELETE FROM audit_results WHERE invoice_id=?", (report["invoice_id"],)),
           ("INSERT INTO audit_results VALUES(?,?,?,?)",
            (report["invoice_id"], datetime.now(timezone.utc).isoformat(timespec="seconds"), report["verdict"],
             json.dumps(report)))])


def load() -> dict[str, dict]:
    """invoice_id -> report."""
    write([(SCHEMA, ())])
    return {r["invoice_id"]: json.loads(r["report"]) for r in query("SELECT * FROM audit_results")}
