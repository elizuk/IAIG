# Evaluation

## Comparative experiment (pending)

Does deterministic financial data and tool access improve reliability? Does retrieval add useful business context and company-specific risks? Compare usability across repetitions, failure modes, latency, tokens and estimated cost.

Use Apple (AAPL), NVIDIA (NVDA), Microsoft (MSFT) and Alphabet Class A (GOOGL). Three repetitions of three variants per company give 36 attempts. This small exploratory sample of large technology companies cannot establish market-wide performance.

- `plain` receives only the ticker as case information. Comparing it with `single_agent` measures the complete approaches, including unequal access to data. It cannot isolate the effect of tools.
- `single_agent` and `single_agent_rag` share one snapshot and selected filing per company. Only the RAG configuration can search that filing. Compare these two to assess the incremental effect of enabling RAG. Actual search use varies.
- Each attempt starts a fresh conversation with the configured model and independent copies of applicable inputs. Order rotates each repetition. Qdrant may reuse an existing index. Record the code revision alongside results since a new invocation reacquires data. `multi_agent_rag` is reserved for later.

### Running the experiment

From `backend/` after [setup](../README.md#run-and-test-locally), use a host-accessible Qdrant URL for RAG. Preflight contacts SEC and market providers only. Inspect MSFT instrument verification, GOOGL share class and P/E eligibility, and NVDA fiscal labels versus reporting dates. Resolve unexpected issues before authorizing paid requests with `--live`.

```powershell
python -m app.evaluation --preflight
python -m app.evaluation --live --companies AAPL --repetitions 1
python -m app.evaluation --live --companies NVDA --variants single_agent --repetitions 1
python -m app.evaluation --live
```

For Compose, run from the project root after building the backend. Replace `--preflight` with the same options above.

```powershell
$results = (New-Item -ItemType Directory -Force .\evaluation\results).FullName
docker compose run --rm -T -v "${results}:/evaluation/results" backend python -m app.evaluation --preflight
```

## Shared output format

Each invocation prints its UTC experiment directory under `evaluation/results/` or `--output-dir`. Preflight writes `results.json` with configuration and eligibility reports. Live runs include shared references, user-facing answers, structured findings, calls, ranked passages and claim citations. Checkpoints replace JSON and UTF-8 `summary.csv` after each attempt. Keep the CSV closed during execution. Failed acquisitions block dependent runs while plain remains independent. Errors and blocked attempts stay in the results and cause a nonzero exit. No automatic analysis retries.

The CSV records one row per attempt with model and prompt identifiers, index version and reuse, outcomes, claim and limitation counts, summary and fallback flags, requested and executed tools, rejections, passage and citation counts, timing and token totals. Null or blank means unavailable or inapplicable. End-to-end time adds acquisition to agent execution for a standalone comparison. Count acquisition once per company for experiment totals. Plain timing excludes reference acquisition.

Optional `--prices prices.json` takes `as_of` (YYYY-MM-DD), `currency` (three letters) and `models` keyed by configured model IDs. Supply per-million rates for `input`, `cached_input`, `output` or `embedding` as applicable. Cached input is deducted from standard input. Reasoning is included in output. Missing required rates or usage leave the estimate null.

## Comparison method

Separate technical success from analytical usefulness. A partial finding may correctly flag missing data. Compare verified results with the original snapshot by exact value, metric, periods and inputs. Count growth, profitability, cash generation, financial health and valuation as applicable when an indicator is available and covered when a verified indicator matches. Structural consistency cannot establish external truth or semantic correctness.

Review each answer against the [UC1 criteria](uc1.md#evaluation), including plain figures against the same references. Check calculations, unsupported claims, material risks, useful abstentions and missing sections. Record horizon, risk, attractiveness and confidence manually where expressed. Inspect queries, full passages, ranks and cited locations for relevance and support. A matching ID establishes retrieval membership only. Cosine scores are not probabilities. Assign relevance judgments before computing retrieval metrics. Report usable answers over all attempts and compare timing and usage alongside failures and index reuse.

The following historical AAPL checks predate the comparative experiment.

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
