"""Add a contract: read it, review what was found, approve it.

  python -m contract_checker.onboarding.run extract C01 path/to/contract.pdf
  python -m contract_checker.onboarding.run show C01
  python -m contract_checker.onboarding.run approve C01
Extracting calls the model, so it costs money. Approving does not.
"""
import hashlib
import json
import sys
from pathlib import Path

from pypdf import PdfReader

from contract_checker.agents.config import load_settings
from contract_checker.agents.graph import build_graph, initial_state
from contract_checker.agents.llm import build_model
from contract_checker.agents.registry import AGENTS
from contract_checker.observability import span, tallying
from contract_checker.ingest import scan
from contract_checker.onboarding import store


def extract(doc_id: str, pdf: Path, model, settings) -> dict:
    pages = [(p.extract_text() or "").replace("\xa0", " ") for p in PdfReader(str(pdf)).pages]
    if not any(t.strip() for t in pages):
        raise ValueError("this PDF has no text layer (a scan); it cannot be read yet")
    store.add_upload(doc_id, pdf.name, pages)
    with tallying() as usage, span("onboarding", doc_id=doc_id, pages=len(pages)) as out:
        graph = build_graph(AGENTS["onboarding"], model, settings)
        final = graph.invoke(initial_state(f"Read the new contract {doc_id}. It has {len(pages)} pages.", doc_id),
                             {"recursion_limit": settings.max_steps})
        out.update(usage=usage)
    if not final.get("report"):
        raise RuntimeError(final.get("failure") or "the agent did not submit a proposal")
    # Added by code after the agent is done: the model can neither see nor change these.
    proposal = {**final["report"], "sha256": hashlib.sha256(pdf.read_bytes()).hexdigest(),
                "warnings": scan.warnings(str(pdf), pages)}
    store.save_proposal(doc_id, proposal)
    return {"proposal": proposal, "usage": usage}


def main(argv: list[str]) -> int:
    match argv:
        case ["extract", doc_id, pdf]:
            settings = load_settings()
            result = extract(doc_id, Path(pdf), build_model(settings), settings)
            print(json.dumps(result, indent=2))
        case ["show", doc_id]:
            item = store.get(doc_id)
            print(json.dumps({"status": item["status"], "proposal": item["proposal"]}, indent=2))
        case ["approve", doc_id]:
            print(json.dumps(store.approve(doc_id)))
        case _:
            print(__doc__, file=sys.stderr)
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
