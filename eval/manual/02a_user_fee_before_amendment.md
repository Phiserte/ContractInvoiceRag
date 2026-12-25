# Query: 'What is the user fee per card?'
contract=O  service_date=2008-06-01

## Stage 1 - filter
104 of 108 chunks eligible (contract clauses + amendments effective <= 2008-06-01).
Amendments included: none

## Stage 2 - keyword (FTS5/BM25)
FTS query: `"What" OR "is" OR "the" OR "user" OR "fee" OR "per" OR "card"`  (any word may match, so common words like 'the' add noise)
101 chunks matched at all. BM25 score shown positive; higher = better, not comparable across queries.

## Stage 3 - vector (bge-small cosine)
All 104 eligible chunks ranked. Cosine range here: top 0.790, median 0.508, lowest 0.396.

## Stage 4 - RRF fusion  (score = 1/(60+kw_rank) + 1/(60+vec_rank))
Max possible score = 0.0328 (rank 1 in both lists). 'norm' = score / max. It is a rank-agreement measure, NOT a probability of correctness.

| # | doc:page | kw rank (bm25) | vec rank (cos) | RRF | norm | section |
|---|---|---|---|---|---|---|
| 1 | O:47 | 1 (12.10) | 2 (0.755) | 0.0325 | 99% | 4.   Customer agrees to indemnify, defen |
| 2 | O:20 | 2 (5.63) | 5 (0.617) | 0.0315 | 96% | 18. DEFINITIONS. The following terms sha |
| 3 | O:47 | 7 (4.48) | 1 (0.790) | 0.0313 | 96% | 4.   Customer agrees to indemnify, defen |
| 4 | O:20 | 3 (4.89) | 7 (0.613) | 0.0308 | 94% | 18. DEFINITIONS. The following terms sha |
| 5 | O:5 | 14 (3.13) | 3 (0.636) | 0.0294 | 90% | 4.4. Payment Services. The following add |
| 6 | O:5 | 6 (4.49) | 13 (0.576) | 0.0289 | 88% | 4.4. Payment Services. The following add |
| 7 | O:5 | 12 (3.19) | 14 (0.575) | 0.0274 | 84% | 4.4. Payment Services. The following add |
| 8 | O:46 | 18 (2.45) | 10 (0.591) | 0.0271 | 83% | 6. Revocation. Customer’s right to recei |

## Top chunk texts

**#1 chunk 103 O p47** (contract)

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

**#2 chunk 59 O p20** (contract)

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

**#3 chunk 104 O p47** (contract)

> Effective January 1, 2005, the fee is $1,500 per year for clients with fewer than 50,000 combined MasterCard credit and debit cards. For
> clients with 50,000 or more cards, the fee is $3,000 per year.
> There may be additional expenses required by MasterCard that have not been determined. For complete information about charges from
> MasterCard for the SecureCode program, see the MasterCard International operating regulations.
> 39
