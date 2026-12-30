"""The supervisor's tools: each one hands work to an agent or reads what is waiting."""
from pathlib import Path

from langchain_core.tools import StructuredTool, tool
from langgraph.config import get_stream_writer

from contract_checker import results
from contract_checker.agents.config import Settings
from contract_checker.agents.run import audit
from contract_checker.database import query
from contract_checker.onboarding import store
from contract_checker.onboarding.run import extract

ROOT = Path(__file__).resolve().parents[3]


def list_invoices(contract_id: str = "", service_month: str = "", only_unaudited: bool = False) -> list[dict]:
    """Invoice ids with contract, month, total and saved verdict (empty if never audited).
    Filter by contract id, month (YYYY-MM), or only those not yet audited."""
    rows = query("""SELECT i.invoice_id, d.doc_id AS contract_id, i.service_month, i.printed_total_cents
                    FROM invoices i JOIN documents d ON d.kind='contract' AND d.party_a=i.seller
                     AND d.party_b=i.buyer ORDER BY i.invoice_date, i.invoice_id""")
    saved = results.load()
    return [{**r, "total": f"{r.pop('printed_total_cents') / 100:.2f}",
             "verdict": saved.get(r["invoice_id"], {}).get("verdict", "")} for r in rows
            if (not contract_id or r["contract_id"] == contract_id)
            and (not service_month or r["service_month"] == service_month)
            and not (only_unaudited and r["invoice_id"] in saved)]


def saved_results(invoice_id: str = "", verdict: str = "") -> list[dict]:
    """Saved audit results without running anything. Give an invoice id for its disputed lines and
    reasons, or a verdict (correct, incorrect, needs_review) to list the invoices with it."""
    found = [r for i, r in results.load().items()
             if (not invoice_id or i == invoice_id) and (not verdict or r["verdict"] == verdict)]
    if invoice_id:
        return [{**r, "lines": [l for l in r["lines"] if l["status"] != "correct"]} for r in found]
    return [{"invoice_id": r["invoice_id"], "verdict": r["verdict"], "summary": r["summary"][:200]} for r in found]


def list_contracts() -> list[dict]:
    """Approved contracts, and uploads still waiting for review."""
    approved = query("SELECT doc_id AS contract_id, party_a, party_b FROM documents WHERE kind='contract'")
    try:
        waiting = query("SELECT doc_id AS contract_id, status FROM contract_proposals WHERE status<>'approved'")
    except Exception:  # the table appears with the first upload
        waiting = []
    return [{**r, "status": "approved"} for r in approved] + waiting


@tool
def approve_contract(contract_id: str) -> str:
    """Ask the person to approve an onboarded contract. Call it alone. Only they can say yes."""
    raise RuntimeError("approval is handled by the approval step")


def make_tools(model, settings: Settings) -> dict:
    """Tools that need the model, built for one supervisor graph."""

    def audit_invoice(invoice_id: str) -> dict:
        """Run the auditor agent on one invoice. Returns the verdict and every disputed line."""
        write = get_stream_writer()
        report = audit(invoice_id, model, settings, lambda text, end="\n": write({"progress": text + end}))
        results.save(report)
        return {**report, "lines": [l for l in report["lines"] if l["status"] != "correct"]}

    def onboard_contract(contract_id: str, pdf_path: str) -> dict:
        """Run the onboarding agent on a contract PDF in the inbox folder, such as inbox/a.pdf.
        Saves a proposal only."""
        path = (ROOT / pdf_path).resolve()
        if not path.is_relative_to(ROOT / "inbox") or path.suffix.lower() != ".pdf" or not path.is_file():
            raise ValueError("pdf_path must be a .pdf file inside the inbox folder")
        proposal = extract(contract_id, path, model, settings)["proposal"]
        # The flagged passages are for the person at approval; they are not fed back into a model.
        flagged = proposal.pop("warnings")
        return {**proposal, "warnings": f"{len(flagged)}, shown to the person at approval"}

    made = [StructuredTool.from_function(f) for f in (audit_invoice, onboard_contract, list_invoices,
                                                       list_contracts, saved_results)]
    return {**{t.name: t for t in made}, "approve_contract": approve_contract}
