# Data notes

## Real
- `raw/contracts/Reynolds_TSA_real.pdf` (52 pages): Reynolds Consumer Products Transition Services Agreement.
- `raw/contracts/OFG_Metavante_real.pdf` (47 pages): Oriental Financial Group / Metavante Technology Outsourcing Agreement.
- Both are public SEC exhibits taken from the CUAD dataset, licensed CC BY 4.0, by The Atticus Project. Files are unchanged.
- OFG pages 8, 13 and 18 have no text layer (scanned/blank); they are stored with empty text and are not OCR'd.

## Synthetic
- `raw/amendments/*_synthetic.pdf` (4): invented amendments that add dated changes the real contracts leave open.
- `raw/invoices/*.pdf` (50): invented invoices (26 OFG, 24 Reynolds), some with planted errors. Addresses and bank details are fake.
- Every synthetic page is footed "SYNTHETIC ... FOR SOFTWARE TESTING ONLY".
- `reference/rate_tables.json` is generated alongside them; `rates` in the DB is loaded from it, with source pages located in the PDFs.

## Evaluation only
- `eval/ground_truth.json` holds the expected verdicts, expected totals and justifying quotes for each invoice.
- It is for scoring the agent. It must never be readable by the agent at runtime, and the database does not contain it.
- Invoice fields in the DB are parsed from invoice PDF text. `invoices.contract_id_hint` is left NULL so the agent must route each invoice itself.

## DB conventions
- Text from pypdf, with non-breaking spaces turned into normal spaces. `page_no` is the 1-based PDF page order.
- Money is stored in cents (integers). `invoice_lines.unit_price_cents` and `qty` are REAL because some prices are fractions of a cent ($0.075).
- `rates.amount` is in dollars. A rate that changes over time has one row per version (`valid_from`/`valid_to`, inclusive).
- Contract doc_ids: `R` (Reynolds), `O` (OFG). Amendment doc_ids: `R_A1`, `R_A2`, `O_A1`, `O_A2`.
- Rebuild with `.venv/bin/python -I tools/build_db.py`, check with `.venv/bin/python -I tools/verify_db.py`.
