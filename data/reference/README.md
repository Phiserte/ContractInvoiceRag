# Real contracts + matching invoices (Contract vs Invoice Checker)

## What is real and what is synthetic
- REAL: `contracts/Reynolds_TSA_real.pdf` (52 pages) and `contracts/OFG_Metavante_real.pdf` (47 pages).
  Public SEC exhibits taken from the CUAD dataset (CC BY 4.0, The Atticus Project).
- SYNTHETIC: 4 amendments (`*_synthetic.pdf`) that add dated changes the real contracts leave open,
  and all 50 invoices (`invoices/`). Every invoice page and amendment is footed "SYNTHETIC ... FOR SOFTWARE
  TESTING ONLY". Addresses and bank details on invoices are invented. Party names are the ones in the contracts.
- Invoice layout follows the sample template you supplied (title, dates, seller and buyer blocks, item table,
  totals, amount in words, remit-to block), with two layout variants.

## Contracts and the clauses that drive the checks
Reynolds Consumer Products - Transition Services Agreement (provider RGHI, recipient RCP)
- Exhibit A fee table: 27 IT services with a monthly fee for 2020 and "TBD" for 2021 (Amendment 1 sets 2021 fees).
- Hourly rates (PM $150, Senior $200, Junior $150, IT consulting $200) and a footnote: the first 3,500 labour
  hours are free (a running total across invoices).
- Term 24 months from 2020-02-04; invoices within 15 days after month end (Section 5.3); payment no later than the
  last business day of the month received (5.4); pass-through of actual third-party cost (Exhibit A G1.3).
- Amendment 2 terminates two services from 2021-07-01.

Oriental Financial Group / Metavante - Technology Outsourcing Agreement (MasterCard SecureCode fees, Exhibit A)
- Hosting $38/month, user fee per card, $0.01 per authentication attempt, optional after-hours support $35,
  set-up $800, HTML conversion $50/document, change requests $275 + $55 per extra item, MasterCard annual fee
  $1,500 (under 50,000 cards) or $3,000, other amounts due 30 days after invoice date, term to 2014-11-30.
- Amendment 1: user fee $0.065 from 2008-10-01. Amendment 2: first 50,000 attempts each month free from 2009-04-01.

## Files
- `invoices/R_INV01..24.pdf` (Reynolds, 22 months + 1 duplicate + 1 outside term)
- `invoices/O_INV01..26.pdf` (OFG, 24 months + 1 duplicate + 1 outside term)
- `ground_truth.json`: per invoice the expected payable amount, difference, failed rules, and for every rule the
  invoice lines and the contract quotes (with page) that justify the verdict
- `rate_tables.json`: the rates as a database would hold them (version-in-force, free-hour allowance, tiers)
- `make_real_dataset.py` (generator), `check_real.py` (verifier: python3 check_real.py .)

## Rules

- Reynolds F1: Monthly fee matches the fee in force
- Reynolds F2: Only services in Exhibit A and not terminated
- Reynolds F3: Hourly rate matches the contract rate
- Reynolds F4: First 3,500 labour hours are free
- Reynolds F5: Arithmetic is correct
- Reynolds F6: Pass-through billed at actual third-party cost
- Reynolds F7: Service month is inside the 24-month term
- Reynolds F8: Invoice sent within 15 days after month end
- Reynolds F9: Due date not earlier than the last business day of the month received
- Reynolds F10: Service month not invoiced twice
- OFG O1: One hosting charge per month
- OFG O2: User fee rate and card count
- OFG O3: Authentication fee and free allowance
- OFG O4: One-time fees (set-up, HTML conversion, change requests)
- OFG O5: MasterCard annual fee tier (January only)
- OFG O6: After-hours support only if elected
- OFG O7: Arithmetic is correct
- OFG O8: Due date at least 30 days after invoice date
- OFG O9: Service month inside the agreement term
- OFG O10: Service month not invoiced twice

## Hard cases included on purpose
- Invoice date after a change but service month before it; service ending next month; free-hour allowance reached
  exactly; first billable month; invoice on day 15; 49,999 cards vs the 50,000 tier; exactly 50,000 attempts.
- Running totals across invoices (free hours), one-time fees that may be billed once, duplicates of an earlier month.

## Limits
- Invoices are clean text PDFs, not scans. Real invoices are private, so these are computed from the real clauses.
- The real contracts leave some things open (2021 Reynolds fees are TBD); the synthetic amendments fill them.
