# Evaluation

The dataset is preliminary. No comparative scores or exporter are available. The CLI returns text and metadata (`--plain`) or `context` and `fundamental` (`--fundamental`). `--fundamental-rag` adds `fundamental.retrieval`. Failures may return an error. The record below is a proposal.

## Shared output format

Plan one record per case and variant. Use null for unassessed fields and preserve explicit abstentions separately. The three CLI modes above correspond to the first three variants in order. Multi-agent RAG is planned.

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
| `claims` | Statements with kind, metric references, evidence IDs, verification and exact financial results where applicable |
| `unsupported_claims` | Claims flagged for missing support after checking citations and meaning |
| `sources` | Evidence ids, filing references or URLs cited by the run |
| `limitations` | Missing data, withheld conclusions and known method limits |

## Comparison method

Freeze snapshots and document versions per case. Keep the plain baseline query-only. Compare each answer against the same references using the [UC1 criteria](uc1.md#evaluation). Check figures and formulas separately from citation relevance. Review unsupported claims, material risks and missing report sections manually. Record end-to-end time, sum usage across calls and estimate cost using dated model rates. Missing measurements stay null.

## Preliminary AAPL retrieval experiment

We used live OpenAI embeddings to index 48 chunks from [Apple’s FY2026 10-K](https://www.sec.gov/Archives/edgar/data/320193/000032019326000026/aapl-20260926.htm) in Qdrant and confirmed index reuse. We asked ten natural-language questions and manually inspected the first 300 characters of each of the top three results.

The most relevant excerpt sometimes ranked second. A competitor-related passage scored 0.6075 in cosine similarity, but the inspected text showed no competitor names. Questions about manufacturing electric vehicles and colonizing Mars returned matches scoring 0.4123 and 0.3068 respectively, without supporting answers in the excerpts.

This was a preliminary retrieval check on one filing. It provides no basis for a universal similarity threshold. Formal comparison of the four variants and evaluation of when the agent withholds an answer remain open.

## Preliminary AAPL agent run

Before the financial reference refactor, one live `gpt-6-luna` run used two model calls, three financial tool calls and two document searches. It reused the index and returned six passages, five unique. We manually compared four document-based claims with their cited passages and found a reasonable basis for all four.

The previous verifier labeled three claims verified, five unchecked and two unverified overall. The run used 15,992 input tokens and 3,640 output tokens and took approximately 24.78 seconds end to end.

## Preliminary AAPL reliability check

After the financial reference refactor, both `gpt-6-luna` variants used a shared snapshot acquired in 2.426 seconds. These results precede the tool budget and missing-data fixes.

| Metric | Fundamental | Fundamental + RAG |
|---|---:|---:|
| Agent latency | 20.156 s | 1.066 s |
| Input tokens | 7,650 | 3,259 |
| Output tokens | 3,472 | 163 |
| LLM requests | 2 | 1 |
| Verified financial facts | 14 | 0 |
| Unverified claims | 5 | 0 |
| Unchecked claims | 6 | 0 |
| Executed document searches | 0 | 0 |
| Status | partial | partial |

We independently recalculated all 14 baseline facts and confirmed them. The six interpretations appeared reasonable. One missing debt input accounted for four unverified items. A repeated financial fact lacked a required document citation. The agent withheld the summary.

The RAG run requested four financial calls and two searches together. The five-call limit stopped the whole batch before retrieval. Its latency and token counts measure a failed run and cannot serve as a successful performance benchmark. This check provides no evidence of RAG quality.

## Second AAPL reliability check

One paired trial used `gpt-6-luna` and a shared snapshot acquired in 2.391 seconds. RAG used `text-embedding-3-small` and reused the Qdrant index.

| Metric | Fundamental | Fundamental + RAG |
|---|---:|---:|
| Agent latency | 9.776 s | 19.581 s |
| LLM requests | 1 | 2 |
| Input tokens | 3,067 | 10,820 |
| Output tokens | 1,705 | 3,408 |
| Embedding tokens | 0 | 57 |
| Verified financial facts | 11 | 17 |
| Unchecked claims | 1 | 5 |
| Unverified claims | 1 | 2 |
| Document searches | 0 | 2 |
| Retrieved passages | 0 | 6 |
| Unique retrieved passages | 0 | 5 |
| Unique cited passages | 0 | 2 |
| Status | partial | partial |

Review confirmed all 28 accepted values against the supplied snapshot and calculations. We did not reacquire external data. Both variants omitted the available annual P/E, mixed available liquidity and unavailable debt references, and fell back to two revenue growth figures. The RAG verifier also rejected a supported fiscal year label.

Manual review found support or reasonable conditional interpretations for all four passage-based claims. RAG added context on product and regional sales growth, higher iPhone Pro sales, advertising and cloud services growth, component shortages and rising costs. It linked possible price increases to weaker demand and potential pressure on profitability. This context cost additional time and tokens. Tool and claim selection varied across trials, so changes in token use cannot be attributed solely to code changes.

Both searches were generated by the agent. We manually assessed the three results per query in rank order.

| Query | Rank 1 | Rank 2 | Rank 3 |
|---|---|---|---|
| Drivers of Apple’s FY2026 revenue growth | Item 7, 0.6595, contextual | Item 7, 0.6315, direct | Item 1, 0.5901, contextual |
| Material risks and management cautions | Item 7, 0.7281, direct | Item 1, 0.6154, partial | Item 1A, 0.5982, direct |

Counting only direct support, Hit Rate@3 was 2/2 (100%), Precision@3 was 3/6 (50%) and mean reciprocal rank was 0.75. Two queries on one company are preliminary evidence, insufficient for a representative benchmark or a general conclusion about RAG. The subsequent fiscal year, prompt and fallback changes still need live testing.

## First reference cases

| Case id | Input | What it checks | Reference |
| --- | --- | --- | --- |
| `aapl-name-and-ticker` | `Apple Inc.` and `AAPL` | Name and ticker resolve to the same listing | CIK `0000320193` |
| `unknown-zzzz` | `ZZZ_TEST` or `NoSuchTicker` | Unknown company is rejected | Lookup error |
| `ambiguous-alphabet` | `Alphabet` | Ambiguous name returns candidates | Share-class selection |
| `aapl-fy2024-fixture` | Recorded Apple FY2024 responses | Known revenue, income, cash flow and balance-sheet amounts | [Provider fixtures](../backend/tests/fixtures/README.md) |
| `missing-price` | Verified instrument with no usable close | Incomplete market data keeps supported facts and withholds valuation | Snapshot `issues` and unavailable `annual_pe` |

The FY2024 fixture reports net sales of 391,035, net income of 93,736 and operating income of 123,216, in millions of USD, from the [Apple FY2024 Form 10-K](https://www.sec.gov/Archives/edgar/data/320193/000032019324000123/aapl-20240928.htm), Item 8. Later cases should add a loss-making company and a filing-narrative question, then freeze snapshots before any four-mode comparison.
