# Evaluation

The dataset is preliminary. No comparative scores or exporter are available. The CLI returns plain text inside a JSON result with subject, mode and prompt revision (`--plain`), or `context` and `fundamental` (`--fundamental`). Failures may instead return an error. Neither emits the proposed record below.

## Shared output format

Plan one record per case and variant. Use null for fields the variant did not assess. Preserve explicit abstentions separately. Map the two current CLI modes to `plain` and `single_agent`. Both RAG variants are planned.

| Field | Meaning |
| --- | --- |
| `case_id` | Stable id of the reference case |
| `mode` | `plain`, `single_agent`, `single_agent_rag` or `multi_agent_rag` |
| `subject` | Company name or ticker given to the run |
| `status` | `complete`, `partial`, `insufficient_data` or `error` |
| `model` | Model id, or `null` when no model ran |
| `prompt_revision` | Prompt revision used, or `null` |
| `latency_ms` | Wall-clock time of the run, when measured |
| `usage` | Token counts when the provider returned them |
| `horizon` | `medium-term`, `long-term`, `extended long-term` or `undetermined` |
| `risk` | `LOW`, `MODERATE`, `HIGH` or `UNKNOWN` |
| `attractiveness` | `FAVORABLE`, `WATCHLIST`, `UNFAVORABLE` or `INSUFFICIENT_DATA` |
| `confidence` | `LOW`, `MODERATE` or `HIGH` for evidence quality, separate from investment risk |
| `claims` | Statements with `kind`, `evidence_ids` and `verification` |
| `unsupported_claims` | Claims flagged for missing support after checking citations and meaning |
| `sources` | Evidence ids, filing references or URLs cited by the run |
| `limitations` | Missing data, withheld conclusions and known method limits |

## Comparison method

Freeze snapshots and document versions per case. Keep the plain baseline query-only. Compare each answer against the same references using the [UC1 criteria](uc1.md#evaluation). Check figures and formulas separately from citation relevance. Review unsupported claims, material risks and missing report sections manually. Record end-to-end time, sum usage across calls and estimate cost using dated model rates. Missing measurements stay null.

## First reference cases

| Case id | Input | What it checks | Reference |
| --- | --- | --- | --- |
| `aapl-name-and-ticker` | `Apple Inc.` and `AAPL` | Name and ticker resolve to the same listing | CIK `0000320193` |
| `unknown-zzzz` | `ZZZ_TEST` or `NoSuchTicker` | Unknown company is rejected | Lookup error |
| `ambiguous-alphabet` | `Alphabet` | Ambiguous name returns candidates | Share-class selection |
| `aapl-fy2024-fixture` | Recorded Apple FY2024 responses | Known revenue, income, cash flow and balance-sheet amounts | [Provider fixtures](../backend/tests/fixtures/README.md) |
| `missing-price` | Verified instrument with no usable close | Incomplete market data keeps supported facts and withholds valuation | Snapshot `issues` and unavailable `annual_pe` |

The FY2024 fixture reports net sales of 391,035, net income of 93,736 and operating income of 123,216, in millions of USD, from the [Apple FY2024 Form 10-K](https://www.sec.gov/Archives/edgar/data/320193/000032019324000123/aapl-20240928.htm), Item 8. Later cases should add a loss-making company and a filing-narrative question, then freeze snapshots before any four-mode comparison.
