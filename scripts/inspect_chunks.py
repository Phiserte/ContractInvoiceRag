"""Inspection report for the chunk index. Run: python scripts/inspect_chunks.py"""
import random
import sqlite3
import statistics

import numpy as np

from contract_checker.retrieval.chunker import DB, n_tokens
from contract_checker.retrieval.index import embed_query

QUERIES = [
    "monthly fee for Autosys job scheduling",
    "hourly rate for a Senior Engineer",
    "when does the agreement end",
    "how many labour hours are free",
    "SecureCode user fee per card",
]
SEED = 42  # fixed so the "random" chunks are the same on every run


def show(c):
    print(f"--- chunk {c['chunk_id']} | {c['doc_id']} p{c['page_no']} | {c['tokens']} tokens | "
          f"amendment={c['is_amendment']} effective={c['effective_date']}")
    print(f"    section_hint: {c['section_hint']!r}")
    print(c["text"])


def main():
    con = sqlite3.connect(DB)
    con.row_factory = sqlite3.Row
    chunks = [dict(r) for r in con.execute("SELECT * FROM contract_chunks ORDER BY chunk_id")]
    pages = {(r["doc_id"], r["page_no"]): r["text"] for r in con.execute(
        "SELECT p.* FROM pages p JOIN documents d USING(doc_id) WHERE d.kind IN ('contract','amendment')")}
    for c in chunks:
        c["tokens"] = n_tokens(c["text"])
    docs = sorted({d for d, _ in pages}, key=lambda d: (len(d), d))

    print("=== 1. Chunks per document (tokens: bge tokenizer) ===")
    print(f"{'doc':6}{'chunks':>7}{'min':>6}{'median':>8}{'max':>6}")
    for d in docs:
        t = [c["tokens"] for c in chunks if c["doc_id"] == d]
        print(f"{d:6}{len(t):>7}{min(t):>6}{statistics.median(t):>8g}{max(t):>6}" if t else f"{d:6}{0:>7}")
    print(f"total {len(chunks)}")

    print("\n=== 2. Problem chunks ===")
    squash = lambda s: "".join(s.split())
    spanning = []
    for c in chunks:  # every line of a chunk must be on its recorded page
        page = squash(pages[(c["doc_id"], c["page_no"])])
        if any(squash(line) not in page for line in c["text"].splitlines()):
            spanning.append(c["chunk_id"])
    print("spanning two pages (text not found on its page):", spanning or "none")
    print("empty:", [c["chunk_id"] for c in chunks if not c["text"].strip()] or "none")
    short = [c for c in chunks if c["tokens"] < 30]
    print("under 30 tokens:", len(short) or "none")
    for c in short:
        print(f"  chunk {c['chunk_id']} {c['doc_id']} p{c['page_no']} ({c['tokens']}): {c['text']!r}")
    print("over 512 tokens (model would truncate):", [c["chunk_id"] for c in chunks if c["tokens"] > 510] or "none")

    print("\n=== 3. Pages with no chunks ===")
    have = {(c["doc_id"], c["page_no"]) for c in chunks}
    missing = [k for k in sorted(pages) if k not in have]
    for d, p in missing:
        print(f"  {d} p{p} ({len(pages[(d, p)].strip())} characters of page text)")
    if not missing:
        print("  none")

    print(f"\n=== 4. Five random chunks (seed {SEED}) ===")
    for c in random.Random(SEED).sample(chunks, 5):
        show(c)

    print("\n=== 5. All chunks from Reynolds page 24 ===")
    for c in chunks:
        if c["doc_id"] == "R" and c["page_no"] == 24:
            show(c)

    print("\n=== 6. Top 3 by cosine similarity only (all documents, no filters) ===")
    matrix = np.stack([np.frombuffer(c["embedding"], dtype=np.float32) for c in chunks])
    for q in QUERIES:
        scores = matrix @ embed_query(q)
        print(f"\nQ: {q}")
        for rank, i in enumerate(np.argsort(-scores)[:3], 1):
            c = chunks[i]
            print(f"  {rank}. {scores[i]:.3f}  {c['doc_id']:5} p{c['page_no']:<3} "
                  f"{' '.join(c['text'].split())[:100]}")


if __name__ == "__main__":
    main()
