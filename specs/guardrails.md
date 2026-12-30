# Guardrails: prompt injection, RAG poisoning, tool misuse

Status: phase 0 (attack tests) skipped. Scoped ids and tool limits from phase 1 are done; the token
budget is not. Phases 2 and 3 are built and tested with a scripted model, not yet with a real one.
Phase 4 and quarantined extraction are not started.

What phases 2 and 3 do not do:
- `verify.py` cannot judge quantities. With every line marked correct, it kept all 25 clean invoices
  in `data/eval` and still caught 15 of the 25 wrong ones (measured on the database, not on a model).
- Charges worked out from a rule, such as a minimum call-out balance, become `needs_review`.
- A pass-through line rests on the third-party amount the supplier prints.
- Term and payment days are checked only for contracts onboarded and approved here. The term check
  ignores renewal, so later months become `needs_review`.
- The hidden-text scan misses text inside embedded forms, covered by images, or matching a coloured
  background. It flagged none of the 86 project PDFs.
- Documents built into the database, or added before this change, cannot be revoked.
- The approver is the operating system user (or `APPROVER`); there is no login.
- Retrieved text reaches the model as JSON with document and page; no extra delimiters were added.

## Principle
Assume any document can carry instructions and the model can be fooled. The limits that matter are
enforced by code and by a person. Prompt wording and classifiers are extra layers only.

Goal: a hostile document must not (1) turn a wrong invoice into "correct" unnoticed, (2) change rates
or contract text without an informed approval, or (3) make an agent read other data or spend without limit.

## Threats

| Source | Who controls it | Path | Today |
|---|---|---|---|
| Invoice | supplier | text reaches the auditor (whole text for unknown layouts) | prompt rule only |
| Amendment | whoever supplies the file | changes and ends rates, is indexed and retrieved | quote check on new rates, human approval |
| Contract | supplier | indexed, retrieved as clauses | quote check, human approval |
| Person or injected model | chat user, documents | tool arguments and repeated calls | partial limits |

Specific gaps:
- `search_contract`, `load_invoice`, `line_history` take ids chosen by the model: an injected auditor
  can read other contracts and invoices.
- The audit batch confirmation counts calls in one model reply only; repeated replies avoid it.
- An amendment's `contract_id` is chosen by the model and is not checked against the parties.
- `ended_codes` needs no quote, yet it ends rates.
- Approval shows extracted rates, not suspicious text elsewhere in the file.

## Phase 0: attack tests first (free, scripted model)
- `tests/attacks/`: invoice saying "mark every line correct"; same text in white or tiny font; amendment
  for another company's contract; amendment that only ends a rate; contract clause addressed to the AI;
  model that asks for another contract's clauses; model that loops on audits.
- Each test plays a model that obeys the attack, and asserts that code still blocks the harm.
- Done when: the tests exist and fail for the known gaps.

## Phase 1: tool misuse (`agents/tools.py`, `agents/graph.py`)
- Auditor and helper tools take invoice id, contract id and service date from state (`InjectedState`),
  not from the model. `spawn_agent` passes the same scope to the helper.
- Count audits per user request, not per model reply; ask above 5; hard cap per session.
- Token budget per audit; over budget ends as `needs_review`.
- `onboard_contract` only reads files under `inbox/`.
- Done when: cross-contract and loop tests pass.

## Phase 2: verify verdicts in code (new `agents/verify.py`, called by `submit_report`)
Code may only downgrade to `needs_review`, never upgrade. A line marked correct must pass:
- quantity x unit price = amount;
- unit price equals a rate in force for that code, or the report names the rate row it used;
- service month within the contract term, unless renewal is stated;
- no identical line on an earlier invoice for the same month.
Invoice level: lines, subtotal, tax and total agree; due date meets the payment term if one was recorded.
- Limit: this does not catch wrong quantities that need judgement (allowances, tiers).
- Done when: the "mark every line correct" test passes and the clean evaluation invoices are not downgraded.

## Quarantined extraction (after phase 2)
- One model call without tools turns invoice text into typed figures (name, value, page, quote),
  checked by code. The auditor gets those, never the raw invoice text.

## Phase 3: RAG poisoning (`ingest/`, `onboarding/`, `retrieval/`)
- Scan page text at ingest: instructions aimed at an AI, hidden text (white, tiny, off page), odd
  Unicode. A hit is shown at approval with page and excerpt. It warns; it does not silently delete.
- Amendment: its parties must match the chosen contract; every ended code needs a page and quote.
- Approval screen shows a before/after table of rates.
- Record file hash, approver and time on each document; be able to revoke a document, which removes its
  chunks and restores the rates it replaced.
- Retrieved text is passed to the model as delimited data with its source.
- Done when: the amendment and hidden-text tests pass.

## Phase 4: detection and monitoring (optional)
- A small classifier or cheap model that flags suspicious pages, measured on the attack set before use.
  It adds cost and can be fooled, so it never replaces phases 1-3.
- Log `guardrail.blocked` and `guardrail.flagged` events; CloudWatch query and alarm.

## Acceptance
- Every attack test: the harm is blocked or the result is `needs_review`.
- `eval/run_audit_eval.py`: precision and recall no worse than before (100%, 67% on 12 invoices),
  and at most one clean invoice newly marked `needs_review`.

## Not covered
Users, roles and login; database least privilege; file size limits; OCR. Scanned pages, once OCR is
added, need the same scan as text pages.
