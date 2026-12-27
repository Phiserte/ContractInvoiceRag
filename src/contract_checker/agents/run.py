"""Audit invoices and stream progress.

Run: python -m contract_checker.agents.run MV-200801-A [more ids] [--json]
Progress goes to stderr; with --json the reports go to stdout, one per line.
"""
import json
import os
import sys

from langgraph.errors import GraphRecursionError

from contract_checker.agents.config import Settings, load_settings
from contract_checker.agents.graph import build_graph, initial_state
from contract_checker.agents.llm import build_model
from contract_checker.agents.registry import AGENTS
from contract_checker.observability import span, tallying
from contract_checker.tools.invoices import get_invoice, month_end


def log(text: str, end: str = "\n"):
    print(text, end=end, file=sys.stderr, flush=True)


def needs_review(invoice_id: str, why: str) -> dict:
    """A failed audit is never reported as correct."""
    return {"invoice_id": invoice_id, "verdict": "needs_review", "lines": [], "summary": f"Audit failed: {why}"}


def audit(invoice_id: str, model, settings: Settings, emit=log, labels: dict | None = None,
          usage: dict | None = None) -> dict:
    """labels (run_id, job_id) are repeated on every log event of this audit."""
    with tallying() as totals, span("audit", invoice_id=invoice_id,
                                    bind={"invoice_id": invoice_id, **(labels or {})},
                                    provider=settings.provider, configured_model=settings.model_name,
                                    db_backend=os.getenv("DB_BACKEND") or "sqlite",
                                    max_steps=settings.max_steps) as out:
        report = _audit(invoice_id, model, settings, emit)
        out.update(verdict=report["verdict"], report=report, usage=totals,
                   status="error" if report["summary"].startswith("Audit failed") else "ok")
        if usage is not None:
            usage.update(totals)
    return report


def _audit(invoice_id: str, model, settings: Settings, emit) -> dict:
    try:
        invoice = get_invoice(invoice_id)  # fail early, before paying for a model call
        graph = build_graph(AGENTS["auditor"], model, settings)
        final, depth = {}, None  # depth of this audit's own events; it may run inside another graph
        start = initial_state(f"Audit invoice {invoice_id}.", invoice_id, invoice["contract_id"] or "",
                              month_end(invoice["service_month"]))
        stream = graph.stream(start,
                              {"recursion_limit": settings.max_steps},
                              stream_mode=["messages", "updates", "values"], subgraphs=True)
        for namespace, mode, data in stream:
            depth = len(namespace) if depth is None else depth
            who = "  helper> " if len(namespace) > depth else ""
            if mode == "messages":
                chunk, meta = data
                if meta.get("langgraph_node") == "model" and chunk.text:
                    emit(chunk.text, end="")
            elif mode == "updates":
                for update in data.values():
                    for m in (update or {}).get("messages", []) if isinstance(update, dict) else []:
                        for call in getattr(m, "tool_calls", []):
                            emit(f"\n{who}-> {call['name']}({json.dumps(call['args'])[:160]})")
                        if m.type == "tool":
                            emit(f"{who}<- {m.name} {'FAILED' if m.status == 'error' else 'ok'}")
            elif data.get("subject") == invoice_id:  # helpers have no subject
                final = data
        if final.get("report"):
            return {"invoice_id": invoice_id, **final["report"]}
        return needs_review(invoice_id, final.get("failure") or "the agent did not submit a report")
    except GraphRecursionError:
        return needs_review(invoice_id, f"step limit of {settings.max_steps} reached")
    except Exception as e:  # API, network or data error: record it and carry on with the next invoice
        return needs_review(invoice_id, f"{type(e).__name__}: {e}")


def main(argv: list[str]) -> int:
    ids = [a for a in argv if a != "--json"]
    if not ids:
        log(__doc__)
        return 2
    try:
        settings = load_settings()
        model = build_model(settings)
    except Exception as e:
        log(f"Could not set up the model: {e}")
        return 2
    failed = False
    for invoice_id in ids:
        log(f"\n=== {invoice_id} ===")
        # Live text is for a person at a terminal. In AWS only the JSON trace lines are wanted.
        report = audit(invoice_id, model, settings, log if sys.stderr.isatty() else lambda *a, **k: None)
        failed |= report["summary"].startswith("Audit failed")
        if "--json" in argv:
            print(json.dumps(report), flush=True)
        else:
            log(f"\nVERDICT: {report['verdict']}\n{report['summary']}")
            for l in report["lines"]:
                log(f"  line {l['line_no']}: {l['status']} - billed {l['billed_amount']}, "
                    f"expected {l['expected_amount']} {l['citations']}\n    {l['reason']}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
