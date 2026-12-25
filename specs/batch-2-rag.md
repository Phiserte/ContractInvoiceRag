# Batch 2: Contract retrieval (local, no cloud)

Purpose: given a query, a contract id and a service date, return the clauses that answer it, with exact page citations.

Batch 2a (now): build chunker and index only; verify by inspection report.
Batch 2b (next): hybrid search and the question->page acceptance tests.

Chunking: section-aware, ~300-400 tokens, small overlap, never across pages. One chunk per amendment clause, with is_amendment and effective_date.
Index: SQLite FTS5 (keyword) + local vectors (BAAI/bge-small-en-v1.5). Merge with reciprocal rank fusion, k=60 (in 2b).
Filters: contract_id required; amendments only if effective_date <= service_date.
Output per result: text, doc_id, page, section_hint, score.
Out of scope: reranker (later batch), any cloud calls.
Acceptance (2b): 20 question->page tests; right page in top 3 for >= 80%; report top-1 and top-3 separately; search.py never reads data/eval/ground_truth.json.
