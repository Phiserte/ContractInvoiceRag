"""Store chunks in contract_chunks, build FTS5, and store local embeddings.

Run:  python -m contract_checker.retrieval.index
Re-running rebuilds the two tables, so rows are never duplicated.
Note: tools/build_db.py recreates the database, so run this again after it.
"""
import sqlite3
import threading
import time
from collections import Counter
from functools import lru_cache
from pathlib import Path

import numpy as np

from contract_checker.retrieval.chunker import DB, MODEL_NAME, build_chunks
from contract_checker.observability import event, span

# BGE's recommended prefix for search queries (not used on stored chunks)
QUERY_PREFIX = "Represent this sentence for searching relevant passages: "

SCHEMA = """
DROP TABLE IF EXISTS contract_chunks_fts;
DROP TABLE IF EXISTS contract_chunks;
CREATE TABLE contract_chunks(
  chunk_id INTEGER PRIMARY KEY,
  doc_id TEXT NOT NULL REFERENCES documents(doc_id),
  page_no INTEGER NOT NULL,
  section_hint TEXT,
  text TEXT NOT NULL,
  is_amendment INTEGER NOT NULL DEFAULT 0,
  effective_date TEXT,
  embedding BLOB NOT NULL);  -- float32, L2-normalised, 384 dims
CREATE VIRTUAL TABLE contract_chunks_fts USING fts5(
  text, content='contract_chunks', content_rowid='chunk_id');
"""


@lru_cache(maxsize=1)
def model():
    from sentence_transformers import SentenceTransformer
    try:
        return SentenceTransformer(MODEL_NAME, device="cpu", local_files_only=True)
    except OSError:
        return SentenceTransformer(MODEL_NAME, device="cpu")  # first run downloads it


def embed(texts: list[str]) -> np.ndarray:
    return model().encode(texts, normalize_embeddings=True, convert_to_numpy=True,
                          show_progress_bar=False).astype(np.float32)


_embed_lock = threading.Lock()  # load and use the embedding model one query at a time


def embed_query(query: str) -> np.ndarray:
    asked = time.perf_counter()
    with _embed_lock:
        started = time.perf_counter()
        vector = embed([QUERY_PREFIX + query])[0]
    event("embedding.query", wait_ms=round((started - asked) * 1000, 1),
          duration_ms=round((time.perf_counter() - started) * 1000, 1))
    return vector


def build_index(db_path: Path = DB) -> int:
    with span("indexing", database=str(db_path), embedding_model=MODEL_NAME) as out:
        with span("chunking") as chunked:
            chunks = build_chunks(db_path)
            chunked["chunks"] = len(chunks)
            for doc_id, n in sorted(Counter(c.doc_id for c in chunks).items()):
                event("chunking.document", doc_id=doc_id, chunks=n)
        with span("embedding", chunks=len(chunks)):
            vectors = embed([c.text for c in chunks])  # compute first, then swap tables
        with span("index_write"):
            con = sqlite3.connect(db_path)
            try:
                con.executescript("BEGIN;" + SCHEMA)
                con.executemany(
                    "INSERT INTO contract_chunks(doc_id,page_no,section_hint,text,is_amendment,effective_date,embedding) "
                    "VALUES(?,?,?,?,?,?,?)",
                    [(c.doc_id, c.page, c.section_hint, c.text, int(c.is_amendment), c.effective_date, v.tobytes())
                     for c, v in zip(chunks, vectors)])
                con.execute("INSERT INTO contract_chunks_fts(contract_chunks_fts) VALUES('rebuild')")
                con.commit()
            finally:
                con.close()
        out["chunks"] = len(chunks)
    return len(chunks)


if __name__ == "__main__":
    print(f"indexed {build_index()} chunks")
