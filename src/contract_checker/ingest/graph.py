"""The ingest graph: sort the files, confirm with the person, then load them one at a time.

Contracts first, then amendments, then invoices. Every pause is a LangGraph interrupt, and no
pause sits in the same step as a paid model call, so resuming never pays twice.
"""
import hashlib
import json
import re
from pathlib import Path
from typing import TypedDict

from langgraph.config import get_stream_writer
from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt
from pypdf import PdfReader

from contract_checker.agents.config import Settings
from contract_checker.database import query
from contract_checker.ingest import readers, scan, store
from contract_checker.observability import event
from contract_checker.onboarding import store as proposals
from contract_checker.onboarding.run import extract

ORDER = ("contract", "amendment", "invoice")


class Ingest(TypedDict):
    paths: list[str]
    files: list[dict]  # {path, sha256, kind}
    at: int
    pending: dict | None  # what was read from the current file, waiting for the person
    done: list[str]


def read_pdf(path: str) -> list[str]:
    pages = [(p.extract_text() or "").replace("\xa0", " ") for p in PdfReader(path).pages]
    if not any(t.strip() for t in pages):
        raise ValueError("no text layer (a scan); it cannot be read yet")
    return pages


def document_id(path: str) -> str:
    """A short id from the file name that no other document has."""
    base = re.sub(r"[^A-Za-z0-9]+", "_", Path(path).stem).strip("_")[:40] or "DOC"
    name, n = base, 2
    while query("SELECT 1 FROM documents WHERE doc_id=?", (name,)):
        name, n = f"{base}_{n}", n + 1
    return name


def describe(title: str, data: dict) -> str:
    lines = [title]
    for key in ("provider", "customer", "contract_id", "effective_date", "start_date", "end_date", "renewal"):
        if key in data:
            lines.append(f"  {key}: {data[key]}")
    for r in data.get("rates", []):
        lines.append(f"  {r['item_code']}: {r['amount']} per {r['unit']}, {r['valid_from']} to {r['valid_to']}")
        lines.append(f"     p.{r['page']}: \"{r['quote']}\"")
    if term := data.get("payment_term"):
        lines.append(f"  payment due {term['days']} days after the invoice date, p.{term['page']}: \"{term['quote']}\"")
    if data.get("changes"):
        lines.append("  Rates before and after:")
        lines += [f"     {c}" for c in data["changes"]]
    lines += [f"  CHECK: {q}" for q in data.get("open_questions", [])]
    lines += [f"  SUSPICIOUS: {w}" for w in data.get("warnings", [])]
    return "\n".join(lines)


def build_ingest(model, settings: Settings, checkpointer=None):
    def say(text: str):
        get_stream_writer()({"progress": text + "\n"})

    def classify(state: Ingest):
        files, done = [], []
        for path in state["paths"]:
            name = Path(path).name
            sha = hashlib.sha256(Path(path).read_bytes()).hexdigest()
            if seen := store.already(sha):
                done.append(f"{name}: already ingested as {seen['ref']}")
                continue
            try:
                kind = readers.classify(model, read_pdf(path))
            except Exception as e:
                done.append(f"{name}: skipped, {e}")
                continue
            say(f"{name}: looks like {'an' if kind[0] in 'aio' else 'a'} {kind}")
            files.append({"path": path, "sha256": sha, "kind": kind})
        files.sort(key=lambda f: ORDER.index(f["kind"]) if f["kind"] in ORDER else len(ORDER))
        return {"files": files, "done": done, "at": 0, "pending": None}

    def confirm(state: Ingest):
        if not state["files"]:
            return {}
        listing = "\n".join(f"  {Path(f['path']).name}: {f['kind']}" for f in state["files"])
        if not interrupt({"prompt": f"I sorted the files like this:\n{listing}\nIs that right?"}):
            return {"files": [], "done": state["done"] + ["stopped: nothing was loaded"]}
        return {}

    def read(state: Ingest):
        """The paid step: read one file."""
        f = state["files"][state["at"]]
        path, name, kind = f["path"], Path(f["path"]).name, f["kind"]
        say(f"reading {name} ({kind}) ...")
        try:
            if kind == "contract":
                doc_id = document_id(path)
                data = extract(doc_id, Path(path), model, settings)["proposal"]
                return {"pending": {"doc_id": doc_id, "data": data}}
            if kind == "amendment":
                pages = read_pdf(path)
                data = readers.read_amendment(model, pages, store.contracts()).model_dump()
                data["warnings"] = store.unnamed_parties(data["contract_id"], pages) + scan.warnings(path, pages)
                data["changes"] = store.rate_changes(data)
                return {"pending": {"doc_id": document_id(path), "data": data}}
            if kind == "invoice":
                pages = read_pdf(path)
                invoice = readers.read_invoice(model, pages)
                return {"pending": {"doc_id": invoice.number, "data": invoice.model_dump(),
                                    "warnings": readers.sum_warnings(invoice) + scan.warnings(path, pages)}}
            raise ValueError("not a contract, amendment or invoice")
        except Exception as e:
            event("ingest.failed", file=name, error=f"{type(e).__name__}: {e}")
            return {"pending": None, "done": state["done"] + [f"{name}: failed, {e}"]}

    def decide_and_save(state: Ingest):
        """Ask the person where needed, then save. No model calls here."""
        f, pending = state["files"][state["at"]], state["pending"]
        result = None
        if pending:
            path, name, kind = f["path"], Path(f["path"]).name, f["kind"]
            doc_id, data = pending["doc_id"], pending["data"]
            try:
                if kind == "invoice":
                    result = load_invoice(name, path, data, pending["warnings"], f["sha256"])
                else:
                    title = f"Approve this {kind} from {name}?"
                    if not interrupt({"prompt": describe(f"\n{title}", data), "title": title, "data": data}):
                        result = f"{name}: not approved, nothing saved"
                    elif kind == "contract":
                        proposals.approve(doc_id)
                        result = f"{name}: contract {doc_id} approved with {len(data['rates'])} rates"
                    else:
                        store.add_amendment(doc_id, data, name, read_pdf(path), f["sha256"])
                        result = f"{name}: amendment {doc_id} applied to {data['contract_id']}"
                if result and ("approved with" in result or "applied to" in result or "loaded as" in result):
                    store.record(f["sha256"], name, kind, doc_id)
            except ValueError as e:
                result = f"{name}: failed, {e}"
        return {"at": state["at"] + 1, "pending": None, "done": state["done"] + ([result] if result else [])}

    def load_invoice(name: str, path: str, data: dict, warnings: list[str], sha256: str) -> str:
        number = data["number"]
        if store.invoice_exists(number):
            return f"{name}: invoice number {number} is already loaded. Possible duplicate, please check."
        matches = store.matching_contracts(data["seller"], data["buyer"])
        if len(matches) != 1:
            known = [c["contract_id"] for c in store.contracts()]
            answer = interrupt({"prompt": f"{name}: which contract covers {data['seller']} -> {data['buyer']}? "
                                          f"One of {known}, or leave empty to skip.", "text": True})
            if answer not in known:
                return f"{name}: skipped, no contract chosen"
            matches = [answer]
        if warnings and not interrupt({"prompt": f"{name}: {'; '.join(warnings)}. Load it for audit anyway?"}):
            return f"{name}: not loaded"
        store.add_invoice(data, matches[0], name, read_pdf(path), sha256)
        return f"{name}: invoice {number} loaded as part of contract {matches[0]}"

    def more(state: Ingest):
        return "read" if state["at"] < len(state["files"]) else END

    graph = StateGraph(Ingest)
    for name, node in (("classify", classify), ("confirm", confirm), ("read", read), ("save", decide_and_save)):
        graph.add_node(name, node)
    graph.add_edge(START, "classify")
    graph.add_edge("classify", "confirm")
    graph.add_conditional_edges("confirm", more, ["read", END])
    graph.add_edge("read", "save")
    graph.add_conditional_edges("save", more, ["read", END])
    return graph.compile(checkpointer=checkpointer)
