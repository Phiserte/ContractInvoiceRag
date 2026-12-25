"""Manual retrieval inspector: shows every stage of search() for one query.

Run: python scripts/explain_search.py "question" CONTRACT_ID YYYY-MM-DD [top_n] [--save file.md]
Shows: which chunks pass the date/contract filter, keyword (BM25) rank+score,
vector (cosine) rank+score, RRF contribution of each, final rank. Read-only.
"""
import sqlite3
import sys
from datetime import date

import numpy as np

from contract_checker.retrieval.chunker import DB
from contract_checker.retrieval.index import embed_query
from contract_checker.retrieval.search import RRF_K, fts_query


def explain(query, cid, day, top_n=8):
    out = []
    p = out.append
    con = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    rows = con.execute(
        """SELECT chunk_id, doc_id, page_no, section_hint, text, is_amendment, effective_date, embedding
           FROM contract_chunks WHERE (doc_id=:c AND is_amendment=0)
           OR (is_amendment=1 AND effective_date<=:d AND doc_id IN (SELECT doc_id FROM amendments WHERE contract_id=:c))
           ORDER BY chunk_id""", {"c": cid, "d": day}).fetchall()
    allrows = con.execute("SELECT COUNT(*) FROM contract_chunks WHERE doc_id=? OR doc_id IN "
                          "(SELECT doc_id FROM amendments WHERE contract_id=?)", (cid, cid)).fetchone()[0]
    allowed = {r["chunk_id"]: r for r in rows}
    match = fts_query(query)
    kw = [(r[0], -r[1]) for r in con.execute(
        "SELECT rowid, bm25(contract_chunks_fts) FROM contract_chunks_fts WHERE contract_chunks_fts MATCH ? "
        "ORDER BY bm25(contract_chunks_fts), rowid", (match,)) if r[0] in allowed]
    con.close()
    matrix = np.stack([np.frombuffer(r["embedding"], dtype=np.float32) for r in rows])
    sims = matrix @ embed_query(query)
    order = np.argsort(-sims, kind="stable")
    vec = [(rows[i]["chunk_id"], float(sims[i])) for i in order]
    kr = {c: (n, s) for n, (c, s) in enumerate(kw, 1)}
    vr = {c: (n, s) for n, (c, s) in enumerate(vec, 1)}
    fused = {}
    for c in allowed:
        fused[c] = sum(1 / (RRF_K + r[c][0]) for r in (kr, vr) if c in r)
    final = sorted(fused, key=lambda i: (-fused[i], i))
    best = 2 / (RRF_K + 1)

    p(f"# Query: {query!r}\ncontract={cid}  service_date={day}\n")
    p("## Stage 1 - filter")
    p(f"{len(rows)} of {allrows} chunks eligible (contract clauses + amendments effective <= {day}).")
    amend = sorted({(r['doc_id'], r['effective_date']) for r in rows if r['is_amendment']})
    p(f"Amendments included: {amend or 'none'}\n")
    p("## Stage 2 - keyword (FTS5/BM25)")
    p(f"FTS query: `{match}`  (any word may match, so common words like 'the' add noise)")
    p(f"{len(kw)} chunks matched at all. BM25 score shown positive; higher = better, not comparable across queries.\n")
    p("## Stage 3 - vector (bge-small cosine)")
    p(f"All {len(vec)} eligible chunks ranked. Cosine range here: top {vec[0][1]:.3f}, median "
      f"{float(np.median(sims)):.3f}, lowest {vec[-1][1]:.3f}.\n")
    p("## Stage 4 - RRF fusion  (score = 1/(60+kw_rank) + 1/(60+vec_rank))")
    p(f"Max possible score = {best:.4f} (rank 1 in both lists). 'norm' = score / max. It is a rank-agreement "
      f"measure, NOT a probability of correctness.\n")
    p("| # | doc:page | kw rank (bm25) | vec rank (cos) | RRF | norm | section |")
    p("|---|---|---|---|---|---|---|")
    for n, c in enumerate(final[:top_n], 1):
        r = allowed[c]
        k = f"{kr[c][0]} ({kr[c][1]:.2f})" if c in kr else "- (no match)"
        v = f"{vr[c][0]} ({vr[c][1]:.3f})"
        p(f"| {n} | {r['doc_id']}:{r['page_no']} | {k} | {v} | {fused[c]:.4f} | {fused[c]/best:.0%} | "
          f"{(r['section_hint'] or '')[:40]} |")
    p("\n## Top chunk texts")
    for n, c in enumerate(final[:3], 1):
        r = allowed[c]
        p(f"\n**#{n} chunk {c} {r['doc_id']} p{r['page_no']}** ({'AMENDMENT eff ' + r['effective_date'] if r['is_amendment'] else 'contract'})\n")
        p("> " + r["text"][:900].replace("\n", "\n> ") + (" ..." if len(r["text"]) > 900 else ""))
    return "\n".join(out)


if __name__ == "__main__":
    a = sys.argv[1:]
    save = a[a.index("--save") + 1] if "--save" in a else None
    if save:
        del a[a.index("--save"):a.index("--save") + 2]
    text = explain(a[0], a[1], date.fromisoformat(a[2]).isoformat(), int(a[3]) if len(a) > 3 else 8)
    print(text)
    if save:
        open(save, "w").write(text + "\n")
