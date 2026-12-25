# Query: 'What is the user fee per card?'
contract=O  service_date=2009-01-15

## Stage 1 - filter
106 of 108 chunks eligible (contract clauses + amendments effective <= 2009-01-15).
Amendments included: [('O_A1', '2008-10-01')]

## Stage 2 - keyword (FTS5/BM25)
FTS query: `"What" OR "is" OR "the" OR "user" OR "fee" OR "per" OR "card"`  (any word may match, so common words like 'the' add noise)
102 chunks matched at all. BM25 score shown positive; higher = better, not comparable across queries.

## Stage 3 - vector (bge-small cosine)
All 106 eligible chunks ranked. Cosine range here: top 0.859, median 0.508, lowest 0.396.

## Stage 4 - RRF fusion  (score = 1/(60+kw_rank) + 1/(60+vec_rank))
Max possible score = 0.0328 (rank 1 in both lists). 'norm' = score / max. It is a rank-agreement measure, NOT a probability of correctness.

| # | doc:page | kw rank (bm25) | vec rank (cos) | RRF | norm | section |
|---|---|---|---|---|---|---|
| 1 | O_A1:1 | 1 (13.35) | 1 (0.859) | 0.0328 | 100% | A1.1 - AMENDMENT NO. 1 - MASTERCARD SECU |
| 2 | O:47 | 2 (12.10) | 3 (0.755) | 0.0320 | 98% | 4.   Customer agrees to indemnify, defen |
| 3 | O:20 | 3 (5.63) | 6 (0.617) | 0.0310 | 95% | 18. DEFINITIONS. The following terms sha |
| 4 | O:47 | 8 (4.48) | 2 (0.790) | 0.0308 | 94% | 4.   Customer agrees to indemnify, defen |
| 5 | O:20 | 4 (4.89) | 8 (0.613) | 0.0303 | 93% | 18. DEFINITIONS. The following terms sha |
| 6 | O:5 | 15 (3.13) | 4 (0.636) | 0.0290 | 88% | 4.4. Payment Services. The following add |
| 7 | O:5 | 7 (4.49) | 14 (0.576) | 0.0284 | 87% | 4.4. Payment Services. The following add |
| 8 | O:5 | 13 (3.19) | 15 (0.575) | 0.0270 | 82% | 4.4. Payment Services. The following add |

## Top chunk texts

**#1 chunk 184 O_A1 p1** (AMENDMENT eff 2008-10-01)

> A1.1 From 2008-10-01, the user fee is $0.065 per card, per month.

**#2 chunk 103 O p47** (contract)

> Exhibit A
> Services & Fees
> The following costs apply to credit and debit card programs using MasterCard® SecureCode™.
> One-time Fees
> Set-up fee: $800 per scheduled implementation.
> One charge for both credit and debit card programs, if SecureCode is implemented for both programs at the same time and both
> programs are at Metavante. Additionally, all card programs must use the same implementation model. Each implementation model is
> considered a separate setup and is billed accordingly.
> HTML Conversion fee: $50 per document if Metavante converts to HTML for clients. This applies to items required for the SecureCode
> Web site, which can include the Terms of Service and Privacy Policy information.
> Change requests: $275 for each individual request. Multiple items submitted on the same request form are billed at $275 for the first
> item and $55 for each subsequent item. This is in reference to chang ...

**#3 chunk 59 O p20** (contract)

>   EE.   “Monthly Base Fee” shall mean the minimum monthly fees payable by Customer to Metavante as specifically set forth in the
> Services and Charges Schedule.
>   FF.   “Network” shall mean a shared system operating under a common name through which member financial institutions are able to
> authorize, route, process and settle transactions (e.g., MasterCard and Visa).
>   GG.   “New Services” shall mean any services that are not included in the Initial Services but which, upon mutual agreement of the
> parties, are added to this Agreement. Upon such addition, New Services shall be included in the term “Services.”
>   HH.   “Performance Warranty” shall have the meaning set forth in Section 6.1.
>   II.   “Plan” shall have the meaning set forth in Section 15.1.
>   JJ.   “Privacy Regulations” shall mean the regulations promulgated under Section 504 of the Gramm-Leach-Bliley Act, Pub. L. 106-
> 102, as  ...
