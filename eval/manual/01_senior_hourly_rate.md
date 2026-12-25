# Query: "What does an hour of a senior engineer's time cost?"
contract=R  service_date=2020-06-15

## Stage 1 - filter
79 of 86 chunks eligible (contract clauses + amendments effective <= 2020-06-15).
Amendments included: none

## Stage 2 - keyword (FTS5/BM25)
FTS query: `"What" OR "does" OR "an" OR "hour" OR "of" OR "a" OR "senior" OR "engineer" OR "s" OR "time" OR "cost"`  (any word may match, so common words like 'the' add noise)
79 chunks matched at all. BM25 score shown positive; higher = better, not comparable across queries.

## Stage 3 - vector (bge-small cosine)
All 79 eligible chunks ranked. Cosine range here: top 0.657, median 0.460, lowest 0.358.

## Stage 4 - RRF fusion  (score = 1/(60+kw_rank) + 1/(60+vec_rank))
Max possible score = 0.0328 (rank 1 in both lists). 'norm' = score / max. It is a rank-agreement measure, NOT a probability of correctness.

| # | doc:page | kw rank (bm25) | vec rank (cos) | RRF | norm | section |
|---|---|---|---|---|---|---|
| 1 | R:30 | 1 (11.53) | 1 (0.657) | 0.0328 | 100% | G1.4 IT Service Category: Project Manage |
| 2 | R:29 | 2 (11.02) | 2 (0.629) | 0.0323 | 98% | G1.3 IT Service Category: General Pass-t |
| 3 | R:34 | 4 (5.97) | 7 (0.546) | 0.0306 | 93% | Section G3: Financial Services |
| 4 | R:33 | 6 (4.61) | 8 (0.542) | 0.0299 | 91% | Section G2: HR Services |
| 5 | R:36 | 3 (6.03) | 12 (0.536) | 0.0298 | 91% | Section G3: Financial Services |
| 6 | R:37 | 12 (3.54) | 5 (0.552) | 0.0293 | 89% | Section G3: Financial Services |
| 7 | R:44 | 11 (3.72) | 6 (0.547) | 0.0292 | 89% | Section G8: Legal and Other Regulatory S |
| 8 | R:50 | 16 (2.99) | 4 (0.561) | 0.0288 | 88% | Section GR4: Procurement |

## Top chunk texts

**#1 chunk 158 R p30** (contract)

> Service Name Description of Service Term
> Monthly Fee (USD) –
> Commencement Date – 2020
> Monthly Fee
> (USD) – 2021
> G1.4.3 Project Management
> Services
> Provision of Project Management
> services and resources and technical
> resources required to deliver projects
> agreed between RGHI and RCP
> (excluding, for the avoidance of doubt,
> Migration Services described in G1.4.4).
> Provision of this Service is subject to
> availability of internal resource within
> RGHI and agreement between the
> Parties. Where this Service is used, the
> rates will be as follows:
> •   Project Manager at $150 / hour
> •   Senior Engineer at $200 / hour
> •   Junior Engineer at $150 / hour
> Any costs for engaging external
> resources will be passed through to
> RCP.
> 24 months from the
> Commencement
> Date
> Quoted hourly rate with respect
> to the particular service to be
> provided
> Plus the pass-through of actual
> third-party costs incurred in
> providin ...

**#2 chunk 156 R p29** (contract)

> Service Name Description of Service Term
> Monthly Fee (USD) –
> Commencement Date – 2020
> Monthly Fee
> (USD) – 2021
> G1.4 IT Service Category: Project Management / IT Consulting3
> G1.4.1 Discretionary
> Enhancements
> Any system changes or enhancements
> to the technical operating environment
> (excluding, for the avoidance of doubt,
> Migration Services described in G1.4.4)
> requested by RCP during the Term
> require agreement between RGHI and
> RCP. Provision of this Service is subject
> to the availability of internal resource
> within RGHI and agreement between the
> Parties regarding the scope of the
> changes/enhancements.
> Where this Service is used, the rates will
> be as follows:
> •   Project Manager at $150 / hour
> •   Senior Engineer at $200 / hour
> •   Junior Engineer at $150 / hour
> 24 months from the
> Commencement
> Date
> Quoted hourly rate with respect
> to the particular service to be
> provided
> Plus the pass-throug ...

**#3 chunk 163 R p34** (contract)

> Section G3: Financial Services
> Service Name Description of Service Term Fee (USD)
> G3.1 Financial Services –
> Technical Accounting
> Provision of support and handover services for technical
> accounting including:
> •   Assistance with accounting guidance in relation to
> specific transactions (i.e. lease review, casualty loss,
> customer contract review, restructures, etc.), including
> research (consistent with past practices) for review by
> RCP management and auditors
> 12 months from the
> Commencement Date
> $125 per person /
> per hour
> Plus pass-through
> of actual third-party
> costs incurred in
> providing the
> service
> G3.2 Financial Services –
> Lease Administration
> Provision of support and handover services for lease
> administration including:
> •   Lease accounting and lease administration services
> consistent with current practices and procedures,
> including but not limited to:
> •   Mass data uploads leveraging E ...
