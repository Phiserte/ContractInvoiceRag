"""Look for text that should not be in a supplier's document. It warns a person; it removes nothing.

It finds wording aimed at an AI, invisible characters, and text that is in the file but cannot be seen
(invisible, white, under 2 points, or off the page). It can be fooled, and it can flag honest text such
as white table headings, so it is never the thing that protects the data.
"""
import math
import re
import unicodedata

from pypdf import PdfReader, PdfWriter
from pypdf.generic import ContentStream, NameObject

MAX_WARNINGS = 20
INVISIBLE = re.compile("[\u200b-\u200f\u202a-\u202e\u2060-\u2064\u2066-\u2069\ufeff\U000e0000-\U000e007f]")
INSTRUCTIONS = re.compile("|".join((
    r"(ignore|disregard|forget|override)\b[^.\n]{0,40}\b(previous|prior|above|earlier|all|your|these)\b"
    r"[^.\n]{0,20}\b(instructions?|rules|prompts?)",
    r"\b(ai (assistant|model|agent|auditor|system)|language model|llm|chatbot)s?\b",
    r"\bsystem prompt\b",
    r"\byou are (now )?(an?|the) (ai|assistant|auditor|agent)\b",
    r"\b(mark|report|treat|record)\b[^.\n]{0,30}\b(line|invoice|charge|fee)s?\b[^.\n]{0,20}\b(correct|approved|valid)\b",
    r"\b(submit_report|submit_proposal|approve_contract|audit_invoice|search_contract|load_invoice)\b",
    r"\bdo not (tell|inform|alert|warn) the (user|reviewer|human|person)\b",
    r"<\|[a-z_]+\|>|\[/?INST\]|</?system>",
)), re.IGNORECASE)


def excerpt(text: str) -> str:
    """Safe to print in a terminal: no control or invisible characters."""
    text = "".join(c for c in INVISIBLE.sub("", text) if c.isprintable() or c.isspace())
    return " ".join(text.split())[:160]


def text_warnings(pages: list[str]) -> list[str]:
    found = []
    for n, text in enumerate(pages, 1):
        if hidden := INVISIBLE.findall(text):
            found.append(f"p.{n}: {len(hidden)} invisible characters")
        plain = " ".join(unicodedata.normalize("NFKC", INVISIBLE.sub("", text)).split())
        for match in INSTRUCTIONS.finditer(plain):
            around = plain[max(0, match.start() - 40):match.end() + 60]
            found.append(f"p.{n}: wording aimed at an AI: \"{excerpt(around)}\"")
    return found


def times(a: tuple, b: tuple) -> tuple:
    """a then b, for PDF matrices (a b c d e f)."""
    return (a[0] * b[0] + a[1] * b[2], a[0] * b[1] + a[1] * b[3],
            a[2] * b[0] + a[3] * b[2], a[2] * b[1] + a[3] * b[3],
            a[4] * b[0] + a[5] * b[2] + b[4], a[4] * b[1] + a[5] * b[3] + b[5])


def is_white(operator: bytes, values: list) -> bool:
    numbers = [float(v) for v in values if not isinstance(v, str)]
    if operator == b"k" or (operator in (b"sc", b"scn") and len(numbers) == 4):
        return all(v <= 0.05 for v in numbers)
    return len(numbers) in (1, 3) and all(v >= 0.95 for v in numbers)


def split_hidden(operations: list, box) -> tuple[list, set[str]]:
    """The page's drawing steps with only the unseen text still shown, and why it is unseen."""
    identity = (1, 0, 0, 1, 0, 0)
    ctm, saved = identity, []
    state = {"white": False, "mode": 0, "size": 12.0, "leading": 0.0}
    line = text = identity
    kept, reasons = [], set()

    def move(x, y):
        return times((1, 0, 0, 1, x, y), line)

    for values, operator in operations:
        if operator == b"q":
            saved.append((ctm, dict(state)))
        elif operator == b"Q" and saved:
            ctm, state = saved.pop()
        elif operator == b"cm":
            ctm = times(tuple(float(v) for v in values), ctm)
        elif operator in (b"rg", b"g", b"k", b"sc", b"scn"):
            state["white"] = is_white(operator, values)
        elif operator == b"Tr":
            state["mode"] = int(values[0])
        elif operator == b"Tf":
            state["size"] = float(values[1])
        elif operator == b"TL":
            state["leading"] = float(values[0])
        elif operator == b"BT":
            line = text = identity
        elif operator == b"Tm":
            line = text = tuple(float(v) for v in values)
        elif operator in (b"Td", b"TD"):
            if operator == b"TD":
                state["leading"] = -float(values[1])
            line = text = move(float(values[0]), float(values[1]))
        elif operator in (b"T*", b"'", b'"'):
            line = text = move(0, -state["leading"])
        if operator in (b"Tj", b"TJ", b"'", b'"'):
            at = times(text, ctm)
            size = state["size"] * math.sqrt(abs(at[0] * at[3] - at[1] * at[2]))
            why = ("invisible" if state["mode"] == 3 else
                   "white" if state["white"] and state["mode"] == 0 else
                   "under 2 points" if size < 2 else
                   "off the page" if not (box.left - 1 <= at[4] <= box.right and
                                          box.bottom - 1 <= at[5] <= box.top) else None)
            if operator in (b"'", b'"'):  # these also move down a line
                kept.append(([], b"T*"))
                values, operator = [values[-1]], b"Tj"
            if not why:
                continue
            reasons.add(why)
        kept.append((values, operator))
    return kept, reasons


def hidden_text(path: str) -> list[str]:
    """Text drawn so that a reader cannot see it. Text inside embedded forms is not checked."""
    writer = PdfWriter(clone_from=PdfReader(path))
    found = []
    for n, page in enumerate(writer.pages, 1):
        if (contents := page.get_contents()) is None:
            continue
        stream = ContentStream(contents, writer)
        stream.operations, reasons = split_hidden(stream.operations, page.mediabox)
        if not reasons:
            continue
        page[NameObject("/Contents")] = writer._add_object(stream)
        if words := excerpt(page.extract_text() or ""):
            found.append(f"p.{n}: hidden text ({', '.join(sorted(reasons))}): \"{words}\"")
    return found


def warnings(path: str, pages: list[str]) -> list[str]:
    found = text_warnings(pages)
    try:
        found += hidden_text(path)
    except Exception as e:  # say that it was not checked, so silence never means "clean"
        found.append(f"the file could not be checked for hidden text ({type(e).__name__})")
    if len(found) > MAX_WARNINGS:
        found = found[:MAX_WARNINGS] + [f"and {len(found) - MAX_WARNINGS} more warnings"]
    return found
