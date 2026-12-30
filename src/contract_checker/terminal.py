"""How the command line looks. Every function returns a string; chat.py decides where it goes.

Text that comes from documents or the model is always wrapped in Text after clean(), so it can neither
use rich markup nor send control codes to the terminal. Colour is used only on a real terminal.
"""
import io
import os
import re
import shutil
import sys
import unicodedata

from rich import box
from rich.console import Console, Group
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

VERDICTS = {"correct": ("✓ correct", "bold green"), "incorrect": ("✗ incorrect", "bold red"),
            "needs_review": ("! needs review", "bold yellow"), "": ("· not audited", "dim")}
COMMANDS = (
    ("/ingest [file or folder]", "add contracts, amendments and invoices (default: inbox/)"),
    ("/invoices", "invoices and their verdicts"),
    ("/show INVOICE_ID", "the saved result of one audit, line by line (free)"),
    ("/contracts", "approved contracts and ones waiting for review"),
    ("/status", "what is waiting"),
    ("/revoke DOC_ID", "remove a document and undo its rate changes (invoices: INV:number)"),
    ("/new", "start a fresh conversation"),
    ("/help", "this list"),
    ("exit", "leave"),
)


# Tool name -> colour and the words the spinner shows while it runs.
TOOLS = {
    "audit_invoice": ("#ff79c6", "auditing"), "load_invoice": ("#8be9fd", "reading the invoice"),
    "line_history": ("#8be9fd", "checking earlier invoices"), "calculate": ("#f1fa8c", "calculating"),
    "search_contract": ("#50fa7b", "searching the contract"), "spawn_agent": ("#bd93f9", "asking a helper"),
    "submit_report": ("#ffb86c", "checking the verdict"), "onboard_contract": ("#ff79c6", "reading the contract"),
    "approve_contract": ("#ffb86c", "waiting for approval"), "read_pages": ("#8be9fd", "reading pages"),
}
LETTERS = {"C": ("█▀▀", "█  ", "▀▀▀"), "O": ("█▀█", "█ █", "▀▀▀"), "N": ("█▄ █", "█ ▀█", "▀  ▀"),
           "T": ("▀█▀", " █ ", " ▀ "), "R": ("█▀█", "█▀▄", "▀ ▀"), "A": ("█▀█", "█▀█", "▀ ▀"),
           "H": ("█ █", "█▀█", "▀ ▀"), "E": ("█▀▀", "█▀▀", "▀▀▀"), "K": ("█ █", "█▀▄", "▀ ▀")}
GRADIENT = ((0, 210, 255), (189, 147, 249), (255, 121, 198))
ANSI = re.compile("\x1b\\[[0-9;?]*[A-Za-z]")


def width() -> int:
    return max(60, min(shutil.get_terminal_size((100, 24)).columns, 110))


def blend(at: float) -> str:
    """The gradient's colour at 0..1."""
    part = min(int(at * (len(GRADIENT) - 1)), len(GRADIENT) - 2)
    f = at * (len(GRADIENT) - 1) - part
    return "#" + "".join(f"{round(a + (b - a) * f):02x}" for a, b in zip(GRADIENT[part], GRADIENT[part + 1]))


def title() -> Text:
    words = ["CONTRACT CHECKER"] if width() >= 76 else ["CONTRACT", "CHECKER"]
    made = Text()
    for word in words:
        rows = [" ".join(LETTERS[c][n] if c != " " else "  " for c in word) for n in range(3)]
        for row in rows:
            for x, char in enumerate(row):
                made.append(char, style=blend(x / max(len(row) - 1, 1)))
            made.append("\n")
    made.rstrip()
    return made


def interactive() -> bool:
    return sys.stdout.isatty()


def clean(value) -> str:
    """Printable characters and line breaks only."""
    return "".join(c for c in str(value) if c in "\n\t" or unicodedata.category(c)[0] != "C")


def text(value, style: str = "") -> Text:
    return Text(clean(value), style=style)


def render(*parts) -> str:
    colour = interactive() and "NO_COLOR" not in os.environ
    depth = "truecolor" if os.getenv("COLORTERM") in ("truecolor", "24bit") else "256"
    console = Console(file=io.StringIO(), width=width(), force_terminal=colour,
                      color_system=depth if colour else None)
    for part in parts:
        console.print(part)
    return console.file.getvalue()


def table(*columns, **options) -> Table:
    made = Table(box=box.SIMPLE_HEAD, header_style="bold cyan", pad_edge=False, **options)
    for column in columns:
        name, settings = column if isinstance(column, tuple) else (column, {})
        made.add_column(name, **settings)
    return made


def panel(body, title: str, style: str = "cyan") -> Panel:
    return Panel(body, title=text(title, f"bold {style}"), title_align="left", border_style=style,
                 box=box.ROUNDED, padding=(0, 1))


def verdict(value: str) -> Text:
    label, style = VERDICTS.get(value, (value, ""))
    return text(label, style)


def banner(summary: str) -> str:
    body = Group(title(), Text(), text("Checks supplier invoices against your contracts.", "bold"), text(summary, "#8be9fd"),
                 text("Type /help for commands, or just ask. Audits and file reading use paid model calls.", "dim"))
    return render(panel(body, "welcome", "magenta"))


def help_screen() -> str:
    made = table("Command", "What it does")
    for name, does in COMMANDS:
        made.add_row(text(name, "bold"), text(does))
    return render(made, text("Or just ask, for example: run the invoices / why is INV-002 wrong?", "dim"))


def note(message: str, style: str = "") -> str:
    return render(text(message, style))


def step(name: str, detail: str) -> str:
    colour = TOOLS.get(name, ("cyan", ""))[0]
    line = Text("-> ", style=f"bold {colour}")
    line.append(clean(name), style=f"bold {colour}")
    line.append(" " + " ".join(clean(detail).split())[:80], style="dim")
    return render(line)


def progress(chunk: str) -> str:
    """Live output of an auditor: colour its tool lines, pass its words through."""
    body = chunk.lstrip("\n")
    lead, helper = chunk[:len(chunk) - len(body)], body.startswith("  helper> ")
    body = body.removeprefix("  helper> ")
    indent = "     helper " if helper else "   "
    if call := re.match(r"-> (\w+)\((.*)\)\s*$", body, re.DOTALL):
        return lead + indent + step(call[1], call[2])
    if done := re.match(r"<- (\w+) (ok|FAILED)\s*$", body):
        mark, style = ("✓", "green") if done[2] == "ok" else ("✗ FAILED", "bold red")
        return lead + indent + render(Text.assemble((f"<- {done[1]} ", "dim"), (mark, style)))
    return clean(chunk)


def totals(rows: list[dict]) -> Text:
    line = Text()
    for value in VERDICTS:
        if count := sum(r["verdict"] == value for r in rows):
            label, style = VERDICTS[value]
            line.append(f"{label}: {count}   ", style=style)
    return line


def invoices(rows: list[dict]) -> str:
    if not rows:
        return note("No invoices yet. Add some with /ingest.", "dim")
    made = table("Invoice", ("Contract", {"overflow": "fold"}), "Month", ("Total", {"justify": "right"}), "Verdict")
    for r in rows:
        made.add_row(text(r["invoice_id"]), text(r["contract_id"]), text(r["service_month"]), text(r["total"]),
                     verdict(r["verdict"]))
    return render(made, totals(rows))


def contracts(rows: list[dict]) -> str:
    if not rows:
        return note("No contracts yet. Add one with /ingest.", "dim")
    made = table(("Contract", {"overflow": "fold"}), "Status")
    for r in rows:
        made.add_row(text(r["contract_id"]), text(r["status"], "green" if r["status"] == "approved" else "yellow"))
    return render(made)


def status(rows: list[tuple[str, str]]) -> str:
    made = Table.grid(padding=(0, 2))
    for name, value in rows:
        made.add_row(text(name, "bold"), text(value))
    return render(panel(made, "Status"))


def report(result: dict) -> str:
    """One audit: the verdict, every line, and why the disputed ones are disputed."""
    made = table(("#", {"justify": "right"}), "Status", ("Billed", {"justify": "right"}),
                 ("Expected", {"justify": "right"}), "Rate", expand=False)
    why = []
    for line in result["lines"]:
        made.add_row(text(line["line_no"]), verdict(line["status"]), text(line["billed_amount"]),
                     text(line["expected_amount"] or "?"), text(line.get("rate_code") or "-"))
        if line["status"] != "correct":
            why.append(text(f"Line {line['line_no']}: {line['reason']}"))
    body = Group(verdict(result["verdict"]), made, *why, text(result["summary"], "dim"))
    style = VERDICTS.get(result["verdict"], ("", "cyan"))[1].split()[-1]
    return render(panel(body, f"Audit of {result['invoice_id']}", style))


def approval(title: str, data: dict) -> str:
    """Everything a person should read before approving a contract or an amendment."""
    facts = Table.grid(padding=(0, 2))
    for key in ("provider", "customer", "contract_id", "effective_date", "start_date", "end_date", "renewal"):
        if key in data:
            facts.add_row(text(key.replace("_", " "), "bold"), text(data[key]))
    parts = [facts]
    if data.get("rates"):
        made = table("Code", ("Price", {"justify": "right"}), "Per", "From", "To", "Page")
        for r in data["rates"]:
            made.add_row(*(text(r[k]) for k in ("item_code", "amount", "unit", "valid_from", "valid_to", "page")))
        parts += [made, text("Quoted from the document:", "bold")]
        parts += [text(f"  {r['item_code']} (p.{r['page']}): \"{r['quote']}\"", "dim") for r in data["rates"]]
    if term := data.get("payment_term"):
        parts.append(text(f"Payment due {term['days']} days after the invoice date, p.{term['page']}: \"{term['quote']}\""))
    if data.get("changes"):
        parts.append(text("\nRates before and after:", "bold"))
        parts += [text(change, "bold yellow") for change in data["changes"]]
    parts += [text(f"CHECK: {q}", "yellow") for q in data.get("open_questions", [])]
    if data.get("warnings"):
        parts.append(panel(Group(*(text(f"SUSPICIOUS: {w}") for w in data["warnings"])), "Read before approving", "red"))
    return render(panel(Group(*parts), title, "yellow"))


def question(message: str) -> str:
    return render(panel(text(message.strip()), "Your decision", "yellow"))


class Busy:
    """A spinner while nothing is being printed. Does nothing unless the output is a terminal."""

    def __init__(self, write, ask):
        self.write, self.ask_person = write, ask
        self.spinner = Console().status("working...", spinner="dots") if interactive() else None

    def start(self):
        if self.spinner:
            self.spinner.start()

    def stop(self):
        if self.spinner:
            self.spinner.stop()

    def out(self, message: str):
        if not message:
            return
        self.stop()
        self.write(message)
        if self.spinner:
            if ran := re.search(r"-> (\w+)", ANSI.sub("", message)):
                doing = TOOLS.get(ran[1], ("", "working"))[1]
                self.spinner.update(f"[magenta]{doing}...")
        if message.endswith("\n"):  # never draw the spinner in the middle of a streamed line
            self.start()

    def ask(self, prompt: str) -> str:
        self.stop()
        answer = self.ask_person(prompt)
        self.start()
        return answer
