# Extra test set: 10 more contracts

Contracts are real, taken from CUAD v1 (The Atticus Project, CC BY 4.0); original file names are in
`sources.json`. All invoices are synthetic. Expected answers are in `expected.json`.


| ID | Contract | Main checks |
|----|----------|-------------|
| C01 | deep systems, managed hosting | monthly fee, bandwidth over 10 GB, hourly rate, term |
| C02 | XImage, software maintenance | annual fee once, 40 free phone hours (running total), on-site minimum |
| C03 | StartEngine, services | per-transaction fees, AML once per user, reversal fee |
| C04 | VIP, data processing outsourcing | per-policy fee, 5,000 monthly minimum, device and hourly rates |
| C05 | BNY Mellon, transfer agent | monthly fee, one-time fee, unit fees with minimums |
| C06 | Marathon, pipeline transport | per-barrel rate by destination, payment days |
| C07 | Enterprise, tank truck carriage | free loading time, minimum charges, flat fees |
| C08 | Redwater, note servicing | per-note fee with minimum, project cap |
| C09 | SFG, FX platform licence | volume bands applied to the whole volume, support fee |
| C10 | VOTOCAST, app hosting | tiered fee by views, billed in arrears |

## Invoices
`invoices/` holds 20 of the harder invoices, each with at least two charge rows. Running either generator
again recreates the full sets of 92 and overwrites `expected.json`.

## Before relying on it
- Expected answers were written from a reading of the pricing pages, not a full legal review. Have a second
  person check them. The checks confirm that each quoted rule is on its cited page, not that it is read correctly.
- Some contracts leave dates or terms open; each assumption is listed in `expected.json`.
- No amendments, taxes, discounts, handwriting or phone photos. Vendor wording is invented, so whether it maps
  clearly to a contract item is a judgement; review the ones the auditor marks `needs_review`.
- Not loaded into `db/app.sqlite`; the current pipeline only reads the original two contracts.
