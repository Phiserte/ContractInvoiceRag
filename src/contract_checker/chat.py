"""The contract checker command line.

Run: contract-checker      (or python -m contract_checker.chat)
/commands run fixed code; anything else goes to the supervisor agent. Both may call the model,
which costs money. Logs go to traces/chat.jsonl, conversation memory to db/chat_memory.sqlite.
"""
import os
import sys
import uuid
from pathlib import Path

from dotenv import load_dotenv
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.errors import GraphRecursionError
from langgraph.types import Command

from contract_checker import document_log
from contract_checker.agents.config import load_settings
from contract_checker.agents.graph import build_graph, initial_state
from contract_checker.agents.llm import build_model
from contract_checker.agents.orchestration import list_contracts, list_invoices
from contract_checker.agents.registry import AGENTS
from contract_checker.ingest.graph import build_ingest
from contract_checker.observability import span

ROOT = Path(__file__).resolve().parents[2]
INBOX = ROOT / "inbox"
HELP = """Commands:
  /ingest [file or folder]  add contracts, amendments and invoices (default: inbox/)
  /contracts                approved contracts and ones waiting for review
  /invoices                 invoices and their audit results
  /status                   what is waiting
  /revoke DOC_ID            remove a document and undo its rate changes (invoices: INV:number)
  /new                      start a fresh conversation
  /help                     this list
  exit
Or just ask, for example: run the invoices / why is INV-002 wrong?"""


def describe(request: dict) -> str:
    if "prompt" in request:
        return request["prompt"]
    p = request["proposal"]
    rates = "\n".join(f"  {r['item_code']}: {r['amount']} per {r['unit']}, {r['valid_from']} to {r['valid_to']}"
                      f"\n     p.{r['page']}: \"{r['quote']}\"" for r in p["rates"])
    questions = "\n".join(f"  - {q}" for q in p["open_questions"]) or "  none"
    return (f"\nApprove contract {request['contract_id']}?\n{p['provider']} -> {p['customer']}, "
            f"{p['start_date']} to {p['end_date']}; renewal: {p['renewal']}\n{rates}\n{payment(p)}"
            f"Open questions:\n{questions}" + "".join(f"\nSUSPICIOUS: {w}" for w in p.get("warnings", [])))


def payment(p: dict) -> str:
    term = p.get("payment_term")
    return f"Payment due {term['days']} days after the invoice date, p.{term['page']}: \"{term['quote']}\"\n" if term else ""


def run_graph(graph, step, config: dict, ask, out) -> None:
    """Stream a graph to the end, pausing for the person whenever it interrupts."""
    while step is not None:
        waiting = []
        for namespace, mode, data in graph.stream(step, config, stream_mode=["messages", "updates", "custom"],
                                                  subgraphs=True):
            if mode == "custom":
                out(data.get("progress", ""))
            elif mode == "messages":
                chunk, meta = data
                if not namespace and meta.get("langgraph_node") == "model" and chunk.text:
                    out(chunk.text)
            elif not namespace:
                waiting += data.get("__interrupt__", ())
                for update in data.values():
                    if isinstance(update, dict):
                        for m in update.get("messages", []):
                            for call in getattr(m, "tool_calls", []):
                                out(f"\n-> {call['name']}({', '.join(map(str, call['args'].values()))[:100]})\n")
                        if update.get("failure"):
                            out(f"\nStopped: {update['failure']}\n")
        step = None
        if waiting:
            request = waiting[0].value
            out(describe(request))
            if request.get("text"):
                step = Command(resume=ask("\n? ").strip())
            else:
                step = Command(resume=ask("\nType yes to confirm: ").strip().lower() == "yes")
    out("\n")


def turn(graph, text: str, config: dict, ask, out):
    """One request to the supervisor."""
    run_graph(graph, initial_state(text), config, ask, out)


def ingest_files(argument: str) -> list[str]:
    target = Path(argument).expanduser() if argument else INBOX
    if target.is_file():
        return [str(target.resolve())] if target.suffix.lower() == ".pdf" else []
    return [str(p.resolve()) for p in sorted(target.glob("*")) if p.suffix.lower() == ".pdf"]


def command(text: str, ingest, config: dict, ask, out) -> bool:
    """Handle a /command. False if it is not one."""
    name, _, argument = text.partition(" ")
    if name in ("/ingest", "/injest"):
        paths = ingest_files(argument.strip())
        if not paths:
            out(f"No PDF files found. Put them in {INBOX} or give a path.\n")
            return True
        run = {"configurable": {"thread_id": "ingest-" + str(uuid.uuid4())}, "recursion_limit": 1000}
        run_graph(ingest, {"paths": paths}, run, ask, out)
        done = ingest.get_state(run).values.get("done", [])
        out("Summary:\n" + "".join(f"  {line}\n" for line in done))
    elif name == "/contracts":
        out("".join(f"  {c['contract_id']}: {c['status']}\n" for c in list_contracts()) or "  none\n")
    elif name == "/invoices":
        out("".join(f"  {i['invoice_id']}  {i['contract_id']}  {i['service_month']}  {i['total']:>12}  "
                    f"{i['verdict'] or 'not audited'}\n" for i in list_invoices()) or "  none\n")
    elif name == "/status":
        invoices, contracts = list_invoices(), list_contracts()
        waiting = [c["contract_id"] for c in contracts if c["status"] != "approved"]
        count = lambda v: sum(i["verdict"] == v for i in invoices)
        out(f"  contracts: {len(contracts) - len(waiting)} approved, waiting: {', '.join(waiting) or 'none'}\n"
            f"  invoices: {count('')} not audited, {count('correct')} correct, {count('incorrect')} incorrect, "
            f"{count('needs_review')} need review\n"
            f"  files in inbox: {len(ingest_files(''))}\n")
    elif name == "/revoke":
        doc_id = argument.strip()
        if not doc_id:
            out("Give a document id, for example /revoke C01 or /revoke INV:C01-1014\n")
        elif ask(f"Revoke {doc_id}? Type yes to confirm: ").strip().lower() != "yes":
            out("Nothing changed.\n")
        else:
            try:
                out(document_log.revoke(doc_id) + "\n")
            except ValueError as e:
                out(f"{e}\n")
    elif name == "/help":
        out(HELP + "\n")
    else:
        return False
    return True


def main():
    load_dotenv()
    traces = ROOT / "traces"
    traces.mkdir(exist_ok=True)
    INBOX.mkdir(exist_ok=True)
    os.environ.setdefault("TRACE_FILE", str(traces / "chat.jsonl"))
    os.environ.setdefault("TRACE_STDERR", "off")
    settings = load_settings()
    model = build_model(settings)
    out = lambda text: print(text, end="", flush=True)
    thread_file = ROOT / "db" / "chat_thread"
    thread = thread_file.read_text().strip() if thread_file.exists() else str(uuid.uuid4())
    with SqliteSaver.from_conn_string(str(ROOT / "db" / "chat_memory.sqlite")) as memory:
        graph = build_graph(AGENTS["supervisor"], model, settings, memory)
        ingest = build_ingest(model, settings, memory)

        def config():
            thread_file.write_text(thread)
            return {"configurable": {"thread_id": thread}, "recursion_limit": settings.max_steps}

        if graph.get_state(config()).next:  # the last session ended in the middle of a request
            thread = str(uuid.uuid4())
        out("Contract checker. Type /help for commands, or just ask.\n")
        while True:
            try:
                text = input("\n> ").strip()
                if text.lower() in ("exit", "quit"):
                    return 0
                if not text:
                    continue
                if text == "/new":
                    thread = str(uuid.uuid4())
                    out("Started a new conversation.\n")
                    continue
                with span("chat_turn", query=text):
                    if text.startswith("/"):
                        if not command(text, ingest, config(), input, out):
                            out("Unknown command. Type /help.\n")
                    else:
                        turn(graph, text, config(), input, out)
            except (EOFError, KeyboardInterrupt):
                return 0
            except GraphRecursionError:
                out("\nThat took too many steps and was stopped.\n")
                thread = str(uuid.uuid4())
            except Exception as e:  # keep the session alive; a half-finished turn cannot be continued
                out(f"\nRequest failed: {type(e).__name__}: {str(e)[:300]}\nStarting a new conversation.\n")
                thread = str(uuid.uuid4())


if __name__ == "__main__":
    sys.exit(main())
