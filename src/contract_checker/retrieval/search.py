"""Hybrid contract search: FTS5 keyword + local vectors, merged by reciprocal rank fusion."""
import re
from datetime import date
from pathlib import Path

import numpy as np

from contract_checker.database import DB, is_postgres, query
from contract_checker.retrieval.index import embed_query
from contract_checker.observability import event, span

RRF_K = 60
# Words too common to tell clauses apart. Postgres drops these itself; SQLite FTS5 does not.
STOP_WORDS = frozenset("a an and are as at be by do does for from how in is it of on or that the this to "
                       "what when which who will with".split())


def keywords(text: str) -> list[str]:
    words = re.findall(r"\w+", text)
    return [w for w in words if w.lower() not in STOP_WORDS] or words


def fts_query(query: str) -> str:
    """Any word may match; each is quoted so punctuation is never read as FTS syntax."""
    return " OR ".join(f'"{w}"' for w in keywords(query))


def keyword_query(text: str) -> str:
    if is_postgres():
        return " | ".join(keywords(text))  # words only, so no tsquery operators get through
    return fts_query(text)


def _keyword_search(match: str, db_path: Path) -> list[dict]:
    """Chunk ids that share words with the question, best first."""
    if is_postgres():  # not BM25: Postgres full-text ranking, which also drops English stop words
        return query("""SELECT chunk_id FROM contract_chunks, to_tsquery('english', ?) q
                        WHERE to_tsvector('english', text) @@ q
                        ORDER BY ts_rank_cd(to_tsvector('english', text), q) DESC, chunk_id""", (match,))
    return query("SELECT rowid AS chunk_id FROM contract_chunks_fts WHERE contract_chunks_fts MATCH ? "
                 "ORDER BY bm25(contract_chunks_fts), rowid", (match,), db_path)


def search(query_text: str, contract_id: str, service_date: str | date, top_k: int = 5,
           db_path: Path = DB) -> list[dict]:
    """Clauses of one contract, as in force on service_date.

    Amendments are included only if effective_date <= service_date.
    Returns dicts with text, doc_id, page, section_hint, score (RRF score).
    """
    if not contract_id:
        raise ValueError("contract_id is required")
    day = (service_date if isinstance(service_date, date) else date.fromisoformat(service_date)).isoformat()
    with span("retrieval", query=query_text, contract_id=contract_id, service_date=day, top_k=top_k) as out:
        results = _search(query_text, contract_id, day, top_k, db_path)
        out["returned"] = len(results)
    return results


def _search(text: str, contract_id: str, day: str, top_k: int, db_path: Path) -> list[dict]:
    if not query("SELECT 1 FROM documents WHERE doc_id=? AND kind='contract'", (contract_id,), db_path):
        raise ValueError(f"unknown contract_id: {contract_id!r}")
    rows = query(
        """SELECT chunk_id, doc_id, page_no, section_hint, text, embedding FROM contract_chunks
           WHERE (doc_id = ? AND is_amendment = 0)
              OR (is_amendment = 1 AND effective_date <= ?
                  AND doc_id IN (SELECT doc_id FROM amendments WHERE contract_id = ?))
           ORDER BY chunk_id""", (contract_id, day, contract_id), db_path)
    allowed = {r["chunk_id"]: r for r in rows}
    match = keyword_query(text)
    keyword = [r["chunk_id"] for r in _keyword_search(match, db_path) if r["chunk_id"] in allowed] if match else []
    if not rows or not match:
        return []

    matrix = np.stack([np.frombuffer(r["embedding"], dtype=np.float32) for r in rows])
    similarity = matrix @ embed_query(text)
    order = np.argsort(-similarity, kind="stable")
    vector = [rows[i]["chunk_id"] for i in order]

    scores: dict[int, float] = {}
    for ranking in (keyword, vector):
        for rank, chunk_id in enumerate(ranking, 1):
            scores[chunk_id] = scores.get(chunk_id, 0.0) + 1.0 / (RRF_K + rank)
    best = sorted(scores, key=lambda i: (-scores[i], i))[:top_k]
    keyword_rank = {c: n for n, c in enumerate(keyword, 1)}
    vector_rank = {c: n for n, c in enumerate(vector, 1)}
    cosine = {rows[i]["chunk_id"]: float(similarity[i]) for i in range(len(rows))}
    event("retrieval.ranked", eligible_chunks=len(rows), keyword_matches=len(keyword))
    for n, i in enumerate(best, 1):
        event("retrieval.chunk", rank=n, chunk_id=i, doc_id=allowed[i]["doc_id"], page=allowed[i]["page_no"],
              keyword_rank=keyword_rank.get(i), vector_rank=vector_rank[i], cosine=round(cosine[i], 3),
              score=round(scores[i], 4), text=allowed[i]["text"])
    return [{"text": allowed[i]["text"], "doc_id": allowed[i]["doc_id"], "page": allowed[i]["page_no"],
             "section_hint": allowed[i]["section_hint"], "score": scores[i]} for i in best]
