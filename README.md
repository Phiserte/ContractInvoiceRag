# Contract vs Invoice Checker
Agentic RAG project: audits supplier invoices against real contracts and synthetic amendments (Strands Agents).

- `data/` raw PDFs, reference files, and `eval/` ground truth (evaluation only, never readable by the agent)
- `db/` SQLite database (`app.sqlite`) built by `tools/build_db.py`
- `tools/` data-layer scripts (build_db, verify_db, dataset checks)
- `specs/` specs; `skills/` markdown procedures the agents follow
- `src/contract_checker/tools/` plain Python tools (rates, invoice history, calculator, contract search)
- `src/contract_checker/agents/` router, auditor, verifier; `mcp/` MCP server (later)
- `tests/` pytest tests; `eval/` evaluation scripts; `scripts/` smoke tests and one-offs

Setup: `source .venv/bin/activate` (Python 3.11), copy `.env.example` to `.env`.
Check install: `python scripts/check_install.py`. Run tests: `pytest`.
