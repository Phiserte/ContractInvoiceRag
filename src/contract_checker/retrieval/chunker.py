"""Turn contract and amendment pages (db/app.sqlite) into chunks.

Contracts: section-aware, ~300-400 tokens, small overlap, never across a page.
Amendments: one chunk per clause, with is_amendment and effective_date.
Token counts use the embedding model's own tokenizer.
"""
import re
import sqlite3
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
DB = ROOT / "db" / "app.sqlite"
MODEL_NAME = "BAAI/bge-small-en-v1.5"

MIN_TOKENS = 300   # break at a heading once a chunk is this big
MAX_TOKENS = 400   # never grow past this
TAIL_TOKENS = 30   # a smaller leftover is merged into the previous chunk on the page
HARD_LIMIT = 500   # the model truncates above 512
OVERLAP_TOKENS = 40

HEADING_RE = re.compile(
    r"^(?:ARTICLE\s+\S+|EXHIBIT\s+\S+|SCHEDULE\s+\S+|Section\s+[\dA-Z]\S*"
    r"|G\d+(?:\.\d+)?\s+IT Service Category"
    r"|Exhibit\s+[A-Z0-9]{1,3}$"
    r"|\d{1,2}(?:\.\d{1,2}){0,3}\.?\s+[A-Z])")
CLAUSE_RE = re.compile(r"^(A\d+\.\d+)\b")


@dataclass
class Chunk:
    doc_id: str
    page: int
    section_hint: str
    text: str
    is_amendment: bool = False
    effective_date: str | None = None


@lru_cache(maxsize=1)
def tokenizer():
    from transformers import AutoTokenizer
    try:
        return AutoTokenizer.from_pretrained(MODEL_NAME, local_files_only=True)
    except OSError:
        return AutoTokenizer.from_pretrained(MODEL_NAME)


def n_tokens(text: str) -> int:
    return len(tokenizer().encode(text, add_special_tokens=False, verbose=False))


def is_heading(line: str) -> bool:
    s = line.strip()
    return len(s) < 140 and bool(HEADING_RE.match(s))


def split_long_line(line: str) -> list[str]:
    if n_tokens(line) <= MAX_TOKENS:
        return [line]
    parts, cur = [], []
    for word in line.split():
        if cur and n_tokens(" ".join(cur + [word])) > MAX_TOKENS:
            parts.append(" ".join(cur))
            cur = []
        cur.append(word)
    return parts + [" ".join(cur)]


def overlap_tail(lines: list[str]) -> list[str]:
    """Last whole lines of a chunk, up to OVERLAP_TOKENS."""
    tail: list[str] = []
    for line in reversed(lines):
        if n_tokens("\n".join([line] + tail)) > OVERLAP_TOKENS:
            break
        tail.insert(0, line)
    return tail


def chunk_page(text: str, hint: str) -> tuple[list[tuple[str, list[str], int]], str]:
    """Return ([(section_hint, lines, n_overlap_lines)], last_heading) for one page."""
    lines = [part for l in text.splitlines() if l.strip() for part in split_long_line(l.rstrip())]
    out: list[tuple[str, list[str], int]] = []
    cur: list[str] = []
    cur_hint, n_overlap = hint, 0
    for line in lines:
        heading = is_heading(line)
        if cur:
            size = n_tokens("\n".join(cur))
            too_big = n_tokens("\n".join(cur + [line])) > MAX_TOKENS
            at_section = heading and size >= MIN_TOKENS
            if at_section or too_big:
                out.append((cur_hint, cur, n_overlap))
                # overlap only when a section is cut mid-way, not at a heading
                cur = [] if heading else overlap_tail(cur)
                if cur and n_tokens("\n".join(cur + [line])) > MAX_TOKENS:
                    cur = []
                n_overlap = len(cur)
                cur_hint = hint
        if heading:
            hint = line.strip()[:100]
        if not cur or (heading and len(cur) == n_overlap):
            cur_hint = hint
        cur.append(line)
    if cur:
        fresh = cur[n_overlap:]
        if (out and n_tokens("\n".join(cur)) < TAIL_TOKENS + OVERLAP_TOKENS
                and n_tokens("\n".join(fresh)) < TAIL_TOKENS
                and n_tokens("\n".join(out[-1][1] + fresh)) <= HARD_LIMIT):
            h, prev, o = out[-1]
            out[-1] = (h, prev + fresh, o)
        else:
            out.append((cur_hint, cur, n_overlap))
    return out, hint


def chunk_contract(doc_id: str, pages: list[tuple[int, str]]) -> list[Chunk]:
    chunks, hint = [], ""
    for page_no, text in pages:
        page_chunks, hint = chunk_page(text, hint)
        chunks += [Chunk(doc_id, page_no, h, "\n".join(ls)) for h, ls, _ in page_chunks]
    return chunks


def split_clause(lines: list[str]) -> list[str]:
    """A clause stays whole unless it exceeds the model limit; then split by
    lines and repeat the clause's first line at the top of each part."""
    whole = "\n".join(lines)
    if n_tokens(whole) <= HARD_LIMIT:
        return [whole]
    head, parts, cur = lines[0], [], [lines[0]]
    for line in lines[1:]:
        if len(cur) > 1 and n_tokens("\n".join(cur + [line])) > MAX_TOKENS:
            parts.append("\n".join(cur))
            cur = [head]
        cur.append(line)
    return parts + ["\n".join(cur)]


def chunk_amendment(doc_id: str, pages: list[tuple[int, str]], effective_date: str) -> list[Chunk]:
    chunks = []
    for page_no, text in pages:
        lines = [l.strip() for l in text.splitlines()
                 if l.strip() and not l.startswith("SYNTHETIC AMENDMENT -")]
        title = lines[0] if lines else ""
        clauses: list[tuple[str, list[str]]] = []
        for line in lines:
            m = CLAUSE_RE.match(line)
            if m:
                clauses.append((m[1], [line]))
            elif clauses:
                clauses[-1][1].append(line)
        if not clauses:  # no numbered clauses: chunk it like a contract
            for c in chunk_contract(doc_id, [(page_no, text)]):
                c.is_amendment, c.effective_date = True, effective_date
                chunks.append(c)
        for number, body in clauses:
            chunks += [Chunk(doc_id, page_no, f"{number} - {title}"[:100], part, True, effective_date)
                       for part in split_clause(body)]
    return chunks


def build_chunks(db_path: Path = DB) -> list[Chunk]:
    con = sqlite3.connect(db_path)
    try:
        docs = con.execute(
            "SELECT doc_id, kind, effective_date FROM documents "
            "WHERE kind IN ('contract','amendment') ORDER BY kind DESC, doc_id").fetchall()
        chunks: list[Chunk] = []
        for doc_id, kind, effective_date in docs:
            pages = con.execute(
                "SELECT page_no, text FROM pages WHERE doc_id=? ORDER BY page_no", (doc_id,)).fetchall()
            if kind == "contract":
                chunks += chunk_contract(doc_id, pages)
            else:
                chunks += chunk_amendment(doc_id, pages, effective_date)
        return chunks
    finally:
        con.close()
