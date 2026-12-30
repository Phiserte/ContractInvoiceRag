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

from contract_checker import document_log, results, terminal
from contract_checker.agents.config import load_settings
from contract_checker.agents.graph import build_graph, initial_state
from contract_checker.agents.llm import build_model
from contract_checker.agents.orchestration import list_contracts, list_invoices
from contract_checker.agents.registry import AGENTS
from contract_checker.ingest.graph import build_ingest
from contract_checker.observability import span

ROOT = Path(__file__).resolve().parents[2]
INBOX = ROOT / "inbox"
def describe(request: dict) -> str:
    if "data" in request:
        return terminal.approval(request["title"], request["data"])
    if "prompt" in request:
        return terminal.question(request["prompt"])
    title = f"Approve contract {request['contract_id']}?"
    return terminal.approval(title, {**request["proposal"], "contract_id": request["contract_id"]})


def run_graph(graph, step, config: dict, ask, out) -> None:
    """Stream a graph to the end, pausing for the person whenever it interrupts."""
    audited = {}  # tool call id -> invoice id
    while step is not None:
        waiting = []
        for namespace, mode, data in graph.stream(step, config, stream_mode=["messages", "updates", "custom"],
                                                  subgraphs=True):
            if mode == "custom":
                out(terminal.progress(data.get("progress", "")))
            elif mode == "messages":
                chunk, meta = data
                if not namespace and meta.get("langgraph_node") == "model" and chunk.text:
                    out(terminal.clean(chunk.text))
            elif not namespace:
                waiting += data.get("__interrupt__", ())
                for update in data.values():
                    if isinstance(update, dict):
                        for m in update.get("messages", []):
                            for call in getattr(m, "tool_calls", []):
                                out("\n" + terminal.step(call["name"], ", ".join(map(str, call["args"].values()))))
                                if call["name"] == "audit_invoice":
                                    audited[call["id"]] = call["args"].get("invoice_id")
                            done = getattr(m, "tool_call_id", None)
                            if done in audited and m.status != "error":
                                if saved := results.load().get(audited.pop(done)):
                                    out("\n" + terminal.report(saved))
                        if update.get("failure"):
                            out("\n" + terminal.note(f"Stopped: {update['failure']}", "bold red"))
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
        out("Summary:\n" + "".join(f"  {terminal.clean(line)}\n" for line in done))
    elif name == "/contracts":
        out(terminal.contracts(list_contracts()))
    elif name == "/invoices":
        out(terminal.invoices(list_invoices()))
    elif name == "/show":
        if saved := results.load().get(argument.strip()):
            out(terminal.report(saved))
        else:
            out("No saved audit for that invoice. /invoices lists them; give one as /show INVOICE_ID\n")
    elif name == "/status":
        invoices, contracts = list_invoices(), list_contracts()
        waiting = [c["contract_id"] for c in contracts if c["status"] != "approved"]
        count = lambda v: sum(i["verdict"] == v for i in invoices)
        out(terminal.status([
            ("contracts", f"{len(contracts) - len(waiting)} approved, waiting: {', '.join(waiting) or 'none'}"),
            ("invoices", f"{count('')} not audited, {count('correct')} correct, {count('incorrect')} incorrect, "
                         f"{count('needs_review')} need review"),
            ("files in inbox", str(len(ingest_files(''))))]))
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
        out(terminal.help_screen())
    else:
        return False
    return True


def line_editing(invoices: list[dict]):
    """Arrow keys, history and tab completion, where the system has readline."""
    try:
        import readline
    except ImportError:
        return
    words = [name.split()[0] for name, _ in terminal.COMMANDS] + [i["invoice_id"] for i in invoices]
    readline.set_completer(lambda typed, n: ([w for w in words if w.startswith(typed)] + [None])[n])
    readline.set_completer_delims(" ")
    readline.parse_and_bind("tab: complete")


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
        busy = terminal.Busy(out, input)
        invoices = list_invoices()
        out(terminal.banner(f"{len(invoices)} invoices, {sum(not i['verdict'] for i in invoices)} not audited, "
                            f"{len(ingest_files(''))} files in inbox/"))
        line_editing(invoices)
        while True:
            try:
                text = input("\n\001\033[1;36m\002›\001\033[0m\002 " if terminal.interactive() else "\n> ").strip()
                if text.lower() in ("exit", "quit"):
                    return 0
                if not text:
                    continue
                if text == "/new":
                    thread = str(uuid.uuid4())
                    out("Started a new conversation.\n")
                    continue
                with span("chat_turn", query=text):
                    busy.start()
                    try:
                        if text.startswith("/"):
                            if not command(text, ingest, config(), busy.ask, busy.out):
                                busy.out(terminal.note(f"Unknown command {text.split()[0]}. Type /help.", "yellow"))
                        else:
                            turn(graph, text, config(), busy.ask, busy.out)
                    finally:
                        busy.stop()
            except EOFError:
                return 0
            except KeyboardInterrupt:
                out("\nStopped. Type exit to leave.\n")
                thread = str(uuid.uuid4())
            except GraphRecursionError:
                out(terminal.note("That took too many steps and was stopped.", "bold red"))
                thread = str(uuid.uuid4())
            except Exception as e:  # keep the session alive; a half-finished turn cannot be continued
                out(terminal.note(f"Request failed: {type(e).__name__}: {str(e)[:300]}\nStarting a new conversation.", "bold red"))
                thread = str(uuid.uuid4())


if __name__ == "__main__":
    sys.exit(main())
