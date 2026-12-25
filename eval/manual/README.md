# Manual retrieval test notes (2026-12-22)

Tool: `python scripts/explain_search.py "<question>" <R|O> <service_date> [top_n] --save eval/manual/<name>.md`
It re-runs the same logic as `search()` but prints every stage.

Saved traces
- 01_senior_hourly_rate.md  - R, 2020-06-15. Correct page R:30 (and R:29) at ranks 1-2; keyword and vector agree (1/1, 2/2).
- 02a_user_fee_before_amendment.md - O, 2008-06-01. Amendment excluded (effective 2008-10-01). Fee table (O:47) is rank 1 and 3.
- 02b_user_fee_after_amendment.md  - O, 2009-01-15. O_A1 (amendment) now eligible and ranks #1 (kw 1, vec 1), so the $0.065 fee beats the base fee table.

How to read "confidence"
- There is none. `score` is a reciprocal-rank-fusion sum 1/(60+rank_kw) + 1/(60+rank_vec). Max 0.0328.
- 'norm' (score/max) barely drops: in trace 01 the 8th result is still 88%. RRF only says how well the two rankings agree,
  not whether the chunk answers the question. Do not threshold on it.
- Better signals to inspect: raw cosine (trace 01: top 0.657 vs median 0.460; trace 02: 0.79-0.86 vs median 0.508),
  and whether keyword and vector ranks agree.

Observations
1. FTS query ORs every word, including stop words (the, of, a, is). BM25 still ranks well, but this adds noise; results
   2-8 are mostly weakly relevant. Candidate improvement: drop stop words.
2. Same page can appear several times (O:47, O:20, O:5 each 2-3 chunks); top-3 by page is fine, but a caller sees duplicates.
3. Pre-amendment, the hit on O:47 also competes with indemnity text (O:47 chunk 4 is unrelated) because both share a page.
4. No-text pages O p8, p13, p18 have no chunks (needs OCR); the index cannot answer anything on them.
