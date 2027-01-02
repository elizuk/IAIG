# Evaluation

## Comparative experiment

Does deterministic financial data and tool access improve reliability? Does retrieval add useful business context and company-specific risks? Compare usability across repetitions, failure modes, latency, tokens and estimated cost.

Use Apple (AAPL), NVIDIA (NVDA), Microsoft (MSFT) and Alphabet Class A (GOOGL). Three repetitions of three variants per company give 36 attempts. This small exploratory sample of large technology companies cannot establish market-wide performance.

- For Experiment 2, `plain_system@v1+plain_analysis@v2` asks the same configured model to use internal knowledge with only the ticker, without a snapshot, tools, web access or retrieval. It requests a qualitative assessment with uncertainty and selective abstention. Comparing it with `single_agent` measures the complete approaches, including unequal access to data. It cannot isolate the effect of tools.
- `single_agent` and `single_agent_rag` share one snapshot and selected filing per company. Both now use short financial aliases. Only RAG can search the filing. Experiment 2 requires an initial model-generated search when eligible and allows a second. These changes prevent a direct like-for-like comparison with Experiment 1.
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

## Experiment 1 — Initial comparative evaluation

Run `20261231T130347858519Z` used `gpt-6-luna` and `text-embedding-3-small` for AAPL, NVDA, MSFT and GOOGL. Three repetitions per variant and company produced 36 attempts.

| Metric | Plain | Fundamental | Fundamental + RAG |
|---|---:|---:|---:|
| Attempted | 12 | 12 | 12 |
| Executed | 12 | 9 | 9 |
| Blocked | 0 | 3 | 3 |
| Mean agent latency | 1.13 s | 15.04 s | 15.11 s |
| Mean LLM tokens | 268 | 9,586 | 10,463 |
| Verified facts | N/A | 126 | 107 |
| Unchecked claims | N/A | 41 | 42 |
| Unverified claims | N/A | 17 | 61 |
| Missing metric references | N/A | 12 | 48 |
| Snapshot mismatches | N/A | 0 | 0 |
| Model summaries returned | N/A | 4/9 | 1/9 |
| Deterministic fallbacks | N/A | 4/9 | 4/9 |

All 12 plain requests executed but refused assessment. Both prompts required evidence the ticker-only baseline never received. This cannot establish a fair comparison with a model allowed to use its own knowledge. Five agent runs returned metric names in place of full keys, leaving 60 unresolved references. Three runs produced zero verified financial facts. The 233 verified results had zero snapshot mismatches. This demonstrates structural consistency only. A successful request can still yield an unusable answer, and semantic quality needs manual review.

Search was optional. Only five of nine executed RAG runs searched (AAPL 1/3, NVDA 3/3, GOOGL 1/3). In the revised runner compare `search_required`, `search_requests` and `search_executions`. Indexing can fail before search execution. Inspect tool errors, retrieved passages and accepted citations separately. Relevance still requires human judgment.

### Filing checks after Experiment 1

- All six MSFT agent attempts were blocked. The [2026 cover](https://www.sec.gov/Archives/edgar/data/789019/000119312526323660/msft-20260630.htm) uses MSFT for common stock and two notes in distinct contexts. After the parser correction, SEC and market preflight `20261231T131823203304Z` found all four listings eligible. GOOGL still lacks class-specific EPS support for annual P/E.
- [NVIDIA Company Facts](https://data.sec.gov/api/xbrl/companyfacts/CIK0001045810.json) showed one positive annual USD `PaymentsToAcquireProductiveAssets` observation per original 10-K, covering [2023-01-30 to 2024-01-28](https://www.sec.gov/Archives/edgar/data/1045810/000104581024000029/nvda-20240128.htm), [2024-01-29 to 2025-01-26](https://www.sec.gov/Archives/edgar/data/1045810/000104581025000023/nvda-20250126.htm) and [2025-01-27 to 2026-01-25](https://www.sec.gov/Archives/edgar/data/1045810/000104581026000021/nvda-20260125.htm). The amounts ($1,069m, $3,236m and $6,042m) include possible software and intangible purchases. PP&E-only payments, FCF and FCF margin remain unavailable.
- The selected 10-K balances lacked `ShortTermBorrowings` despite reporting both long-term debt maturities. [Apple](https://data.sec.gov/api/xbrl/companyfacts/CIK0000320193.json) reported $1,997m commercial paper on 2026-09-26 and [Alphabet](https://data.sec.gov/api/xbrl/companyfacts/CIK0001652044.json) reported zero on 2025-12-31. Neither establishes total short-term borrowing. NVIDIA's 2026-01-25 `DebtCurrent` and `LongTermDebtCurrent` both showed $999m. The former overlaps current maturities and can include leases. Debt indicators remain unavailable.

## Experiment 2 — Revised comparison

On 2026-12-31, run `20261231T135055949838Z` repeated the four-company comparison (AAPL, NVDA, MSFT, GOOGL) with three repetitions per variant, `gpt-6-luna` and `text-embedding-3-small`. All 36 attempts succeeded. JSON and CSV metrics matched.

### Automated results

| Metric | Plain | Fundamental | Fundamental + RAG |
|---|---:|---:|---:|
| Executed | 12 | 12 | 12 |
| Blocked | 0 | 0 | 0 |
| Mean agent latency | 6.88 s | 8.96 s | 11.87 s |
| Median agent latency | 6.84 s | 9.45 s | 11.61 s |
| Mean end-to-end latency | 6.88 s | 11.28 s | 14.18 s |
| Mean LLM tokens | 1,142 | 8,827 | 13,336 |
| Total LLM tokens | 13,707 | 105,926 | 160,030 |
| Verified results | N/A | 290 | 236 |
| Unchecked claims | N/A | 64 | 79 |
| Unverified claims | N/A | 6 | 12 |
| Missing metric references | N/A | 0 | 0 |
| Snapshot mismatches | N/A | 0 | 0 |
| Model summaries returned | N/A | 3/12 | 3/12 |
| Deterministic fallbacks | N/A | 9/12 | 9/12 |

All 24 agent findings were `partial`. Data gaps, unsupported claims or conservative summary checks can limit an answer even when execution succeeds. All 526 verified financial results matched their supplied snapshots. That checks internal consistency only. RAG used about 32% more agent time and 51% more LLM tokens on average than Fundamental. No prices were supplied for cost estimates.

Every agent run covered all applicable dimensions under the [automated definition](#comparison-method). One matching indicator can cover a dimension even when others are unavailable.

| Company | Applicable dimensions | Fundamental | Fundamental + RAG |
|---|---:|---:|---:|
| AAPL | 5 | 3/3 | 3/3 |
| NVDA | 4 | 3/3 | 3/3 |
| MSFT | 5 | 3/3 | 3/3 |
| GOOGL | 4 | 3/3 | 3/3 |

All four lacked `ShortTermBorrowings`. Liquidity still covered financial health. NVDA lacked qualifying capital expenditure, so free cash flow and its margin remained unavailable. GOOGL's multiple common share classes prevented annual P/E attribution. Both variants covered valuation wherever applicable.

### Changes between experiments

| Metric | Experiment 1 | Experiment 2 |
|---|---:|---:|
| Executed analyses | 30/36 | 36/36 |
| Plain refusals | 12/12 | 0/12 |
| Missing financial references | 60 | 0 |
| Blocked MSFT analyses | 6 | 0 |
| Executed RAG runs with retrieval | 5/9 | 12/12 |
| Executed agent runs without verified facts | 3 | 0 |
| Full applicable coverage across agent attempts | 15/24 | 24/24 |
| Snapshot mismatches | 0 | 0 |

Independent knowledge-based prompts changed the plain baseline's methodology. The agents switched to short aliases constrained by schema enums, and eligible RAG runs required an initial search. All six MSFT agent runs succeeded after the cover parser correction. Reliability improved in this sample, but simultaneous changes prevent attributing gains to individual fixes or drawing statistical conclusions.

### Retrieval and documentary support

The 12 RAG runs made 13 searches and retrieved 39 passages. They produced 30 document-referencing statements and cited 19 passages when counting unique IDs within each run and summing across runs. No RAG citation used an unknown ID.

**Exploratory AI-assisted review.** A passage counted as relevant if it directly addressed at least one material part of the agent's question. Across all 13 queries, 28/39 passages qualified (Precision@3 71.8%). Every first result qualified (Hit Rate@3 100%, mean reciprocal rank 1.00). The review judged 27/30 statements sufficiently supported or reasonable conditional interpretations (90%). Three required correction.

No independent human judges assessed these results. The agent generated broad, partly repetitive questions about four large technology companies. This small exercise cannot establish general retrieval quality, reliable abstention on unsupported questions or resistance to document-based prompt injection.

### Exploratory assessment of answers

An AI reviewer scored all 36 responses on six equally weighted criteria from 0 to 5. Totals use unrounded averages.

| Criterion | Plain | Fundamental | Fundamental + RAG |
|---|---:|---:|---:|
| Factual correctness | 3.17 | 4.50 | 4.50 |
| Completeness | 4.00 | 4.00 | 4.67 |
| Justification | 3.17 | 4.25 | 4.42 |
| Risk identification | 4.00 | 1.00 | 3.67 |
| Transparency | 5.00 | 5.00 | 5.00 |
| Readability and usefulness | 5.00 | 3.25 | 3.25 |
| **Total out of 30** | **24.33** | **22.00** | **25.50** |

Plain answers were broad and readable but often relied on older knowledge without traceable sources. Fundamental supplied consistent calculations with limited business and risk context. RAG added company-specific explanations that helped interpret the figures.

The reviewer knew the variants. Plain answers were standalone assessments, while the Fundamental findings were intermediate outputs with different responsibilities and information access. These scores cannot establish superiority. Independent human evaluation remains pending.

### Where reasoning failed

Some answers confused revenue growth with acceleration. The FY2024 rates below come from annual reports. FY2025 and FY2026 rates come from the Experiment 2 snapshots.

- **Microsoft** grew revenue by [15.67% in FY2024](https://www.microsoft.com/investor/reports/ar24/), then 14.93% and 17.79%. Growth slowed before accelerating. Several answers claimed acceleration in both years.
- **NVIDIA** grew revenue by [about 126% in FY2024](https://www.sec.gov/Archives/edgar/data/1045810/000104581024000106/a2024annualreport.pdf), then 114.20% and 65.47%. One answer claimed FY2025 growth accelerated.
- **Document interpretations** included a Microsoft answer reversing the relationship between AI infrastructure costs and efficiency improvements and an Alphabet answer extending a claim about certain non-advertising revenue categories to the whole group.

A valid passage ID cannot show whether a claim preserves the source's meaning. Future Reviewer tests should check trend direction, causality and scope against these examples. Whether a Reviewer catches such errors remains open.

## Integrated analytical workflow

On 2027-01-02, run `20270102T094048Z-integrated` at `b944555` used the [compiled graph](architecture.md#shared-analysis-workflow) once per company in the order below. AAPL counted as the smoke test. GPT-6 Luna ran Fundamental v9 without retrieval, Market v3 and Risk v2 with two searches each. All four filings required ingestion. The market session was 2026-12-31 throughout.

| Company | Annual period end | Acquisition / parallel stage / total (s) | Three-way overlap (s) | Model calls | LLM tokens | Complete findings |
|---|---|---|---:|---:|---:|---|
| AAPL | 2026-09-26 | 2.73 / 15.91 / 18.65 | 7.80 | 5 | 26,832 | Market |
| MSFT | 2026-06-30 | 4.08 / 17.70 / 21.78 | 6.74 | 5 | 26,814 | Market |
| NVDA | 2026-01-25 | 2.57 / 19.54 / 22.12 | 4.56 | 6 | 31,030 | None |
| GOOGL | 2025-12-31 | 2.42 / 12.91 / 15.34 | 6.12 | 6 | 31,441 | None |

All workflows completed. Each acquired one unchanged snapshot, stayed within tool budgets and delivered three intact findings to Reviewer once after all branches finished. Decision remained undecided. Ten findings were partial. No provider errors, acquisition retries or rate limits were observed. Separate branch traces recorded 116,117 LLM tokens and 127,906 embedding tokens over 18 embedding requests. Risk finished last in every run and used 58% of LLM tokens. There was no sequential control. The earlier standalone Risk v2 run reused indexes.

**Four-company observations.** All 156 verified fact entries matched the snapshots, with 106 distinct metric keys. Of 62 model statements including nested risks, 60 remained unchecked. AAPL Risk 2 and GOOGL Risk 3 each cited an unknown passage ID in a scenario and remained unverified. MSFT Fundamental claimed acceleration into FY2025 without an FY2024 growth rate. NVDA Market withheld its summary and Risk left customer concentration unresolved. GOOGL's annual figures lagged the close by a year. Missing debt inputs affected all four. See the run's local `report.md`, `summary.csv` and ticker JSON files under `evaluation/results/` for evidence and measurements.

**Human decision.** We accepted the integrated baseline after reviewing NVDA and GOOGL. Parallel execution preserved evidence, the agents contributed complementary perspectives and we found no material numerical contradictions in those two companies. Partial findings were useful and appropriate. The verifier correctly flagged GOOGL's unsupported scenario citation. We accept the missing NVDA Market summary as a limitation. One attempt per company cannot establish repeatability. NVDA and GOOGL are the default development cases until explicitly expanded. The four-company benchmark is unchanged.

## Standalone Market Agent

**Live comparison.** On 2027-01-01, `gpt-6-luna` ran once per company (AAPL, MSFT, NVDA and GOOGL) per revision. The `market_analysis@v2` CLI run (`20270101T104410102615Z`) supplied the frozen `AnalysisContext` for each corresponding `market_analysis@v3` call (`20270101T110237841946Z-market-v3`). Only the Market prompt changed in the model inputs. Latency below measures model calls because only the CLI acquired data.

Independent recalculation from captured inputs matched all 24 historical values across six indicators per company (monthly, quarterly and annual returns, volatility and both drawdowns) and all three supported annual P/E values. GOOGL's issuer-wide EPS could not be tied to a unique share class. NVDA's v2 CLI exited with code 1 for unrelated missing capital expenditure inputs despite a complete Market finding.

| Original live results | v2 | v3 |
|---|---:|---:|
| Verified facts | 56 | 57 |
| Unchecked interpretations | 14 | 11 |
| Unverified claims | 0 | 1 |
| Eligible areas covered | 11/11 | 10/11 |
| Accepted summaries | 4/4 | 3/4 |
| Input tokens | 7,168 | 8,248 |
| Output tokens including reasoning | 9,460 | 8,172 |
| Total tokens | 16,628 | 16,420 |
| Interpretation words | 651 | 557 |
| Mean LLM latency | 7.73 s | 8.74 s |

**Exploratory AI-assisted review.** V3 asked the model to apply methodological constraints silently, explain why relationships matter to investors and flag material reporting gaps. It repeated fewer definitions, related AAPL's improving operations to valuation and contrasted MSFT's price losses with stronger earlier fiscal results. NVDA's answer acknowledged the reporting lag but gave little weight to nearly eleven months between fiscal year-end and the close. Annual earnings alone cannot establish current profitability or relative value. Four pairs cannot establish superiority or semantic correctness.

**Subsequent offline correction.** The digit guard rejected “52-week high” in NVDA's v3 risk interpretation, losing risk coverage and suppressing the summary. With the [label correction](architecture.md#standalone-market-agent), a fixture using the recorded interpretations retained the original evidence, classified risk as unchecked and covered all three areas. The raw v3 summary was unavailable, so its acceptance remains unknown. All four raw v2 replays and fixtures from the other three v3 findings reproduced the saved findings.

**Next review.** Check whether the integrated workflow preserves reporting lags and valuation qualifications before extending valuation inputs.

## Offline replay of analytical verification

The [shared verifier](architecture.md#data-contracts) now warns about likely quantities while leaving prose accuracy for semantic review. Original results below refer to saved outputs. Replays used no live services.

| Risk v1 company | Unchecked interpretations, original → replay | Usable scenarios | Verified facts | Status |
|---|---:|---:|---:|---|
| AAPL | 4 → 4 | 3 → 3 | 5 | partial |
| MSFT | 0 → 4 | 0 → 3 | 8 | unavailable → partial |
| NVDA | 4 → 5 | 4 → 5 | 10 | partial |
| GOOGL | 4 → 4 | 3 → 3 | 9 | partial |

The original live run `20270101T152137671274Z-risk-v1` retained 12 of 17 interpretations and 10 of 14 scenarios. Offline replay `20270101T154856897067Z-verification` reused the raw responses, snapshots, aliases and retrieved evidence. MSFT's inline IDs and NVDA's H20 product name no longer blocked review. All restored references resolved. Only MSFT's summary changed. All 32 facts matched, with no new rejections or quantity warnings. These results establish structural eligibility only.

All four Market v2 raw responses reproduced their findings exactly. Market v3 retained findings only. The saved NVDA “52-week high” statement triggered no warning and its metric sources matched, but its original summary remains unavailable.

Experiment 2 retained resolved Fundamental statements and document citation traces. Rechecking these changed 16 of 18 rejected statements to unchecked, with all 526 facts unchanged and no quantity warnings. Two baseline claims still supplied IDs without retrieval. The original model summaries behind 18 fallbacks were unavailable. The [MSFT growth error](#where-reasoning-failed) illustrates the remaining risk. A valid citation and an unflagged year can accompany an incorrect trend.

## Standalone Risk Agent

We compared the [v1 replay](#offline-replay-of-analytical-verification) with live run `20270101T160218133793Z-risk-v2` under the same simplified verifier. Each prompt ran once per company on the same four frozen contexts, eligible original 10-Ks and financial and market indicators. Both used GPT-6 Luna with medium reasoning, `uc1_system@v1` and the same tool budgets. Each chose its own queries, so retrieved evidence could differ. Timing and token counts come from the original live executions.

| Measure | v1 | v2 |
|---|---:|---:|
| Usable interpretations / scenarios | 17 / 14 | 13 / 13 |
| LOW / MODERATE / HIGH / UNKNOWN | 0 / 17 / 0 / 0 | 0 / 9 / 1 / 3 |
| Standalone market risks | 4 | 0 |
| Risks citing metrics and passages | 5 | 5 |
| Verified quantitative facts | 32 | 10 |
| Unique passages returned / cited | 22 / 17 | 20 / 15 |
| Input tokens | 53,587 | 57,516 |
| Output tokens including reasoning | 9,109 | 9,809 |
| Reasoning tokens | 5,268 | 6,361 |
| Total model tokens | 62,696 | 67,325 |
| Total model execution time | 48.41 s | 52.91 s |
| Overall analysis time | 70.41 s | 56.27 s |

Both versions made eight searches. Repeated passages rose from two to four. V1 spent 127,602 embedding tokens building indexes. V2 reused all four indexes. Query embeddings used 377 and 351 tokens respectively. Index reuse confounds the time comparison and accounts for the indexing savings. Model time and total model tokens both increased.

**Human decision.** After independent review we accepted [v2](../backend/app/prompts/risk_analysis.v2.md) for the standalone MVP. More explicit materiality reasoning, meaningful use of UNKNOWN and less repetitive market commentary make the findings more useful to the future Reviewer and Decision agents. Every v2 risk included a usable scenario, compared with 14 of 17 in v1. The sample also showed less use of quantitative evidence and some lost coverage.

- **AAPL** distinguished the ability to absorb costs through profitability and cash generation from the difficulty of obtaining components or switching suppliers quickly.
- **NVDA** distinguished concentrated direct sales from dependence on downstream users. V2 missed the passage linking export controls to H20 inventory consequences. Its UNKNOWN rating reflects limited retrieval coverage.
- **MSFT** separated infrastructure underuse from operating cost pressure more clearly but omitted the earlier cybersecurity exposure.
- **GOOGL** explained infrastructure efficiencies more explicitly but left a more direct Search revenue passage uncited and repeated technical references in prose.

Structural checks establish eligibility for review. The human judgment concerns analytical usefulness in these four cases. One run per version per company cannot establish general superiority.

## Preliminary AAPL retrieval experiment

These checks predate both experiments. We indexed 48 chunks from [Apple’s FY2026 10-K](https://www.sec.gov/Archives/edgar/data/320193/000032019326000026/aapl-20260926.htm) with live OpenAI embeddings and confirmed Qdrant reuse. For ten questions we manually inspected the first 300 characters of each top-three match. Better passages sometimes ranked second. A competitor excerpt scored 0.6075 without naming competitors. Electric vehicles and Mars returned matches at 0.4123 and 0.3068 without supporting answers. This gives no universal relevance threshold.

## Preliminary AAPL agent run

Before the financial reference refactor, one live `gpt-6-luna` run reused the index. Two model calls, three financial calls and two searches returned six passages (five unique). We found a reasonable basis for four document claims. The old verifier counted three verified, five unchecked and two unverified claims overall. The run used 15,992 input and 3,640 output tokens in about 24.78 s end to end.

## Preliminary AAPL reliability check

After the financial reference refactor, both paired trials used `gpt-6-luna` and returned partial findings. Snapshot acquisition took 2.426 s in the first pair and 2.391 s in the second.

| Metric | First Fundamental | First RAG | Second Fundamental | Second RAG |
|---|---:|---:|---:|---:|
| Agent latency | 20.156 s | 1.066 s | 9.776 s | 19.581 s |
| Input / output tokens | 7,650 / 3,472 | 3,259 / 163 | 3,067 / 1,705 | 10,820 / 3,408 |
| LLM requests / searches | 2 / 0 | 1 / 0 | 1 / 0 | 2 / 2 |
| Verified / unchecked / unverified | 14 / 6 / 5 | 0 / 0 / 0 | 11 / 1 / 1 | 17 / 5 / 2 |

We recalculated all 14 first-pair facts. Missing debt accounted for four rejections and a repeated fact lacked a required citation. The summary was withheld. RAG requested four financial calls and two searches together. The old five-call limit stopped the whole batch. Its timing measures a failed run.

## Second AAPL reliability check

We checked 28 accepted values against the shared snapshot. Both variants omitted annual P/E, mixed available liquidity with missing debt and fell back to two growth figures. RAG rejected a supported fiscal label. It reused the index with `text-embedding-3-small` (57 embedding tokens), retrieving six passages, five unique and two cited. We found support or reasonable conditional interpretations for all four claims about sales drivers, costs and demand risks.

| Agent question | Rank 1 | Rank 2 | Rank 3 |
|---|---|---|---|
| FY2026 revenue drivers | Item 7, 0.6595, contextual | Item 7, 0.6315, direct | Item 1, 0.5901, contextual |
| Risks and management cautions | Item 7, 0.7281, direct | Item 1, 0.6154, partial | Item 1A, 0.5982, direct |

Counting direct support only, manual Hit Rate@3 was 2/2, Precision@3 was 3/6 and mean reciprocal rank was 0.75. Two questions on one filing cannot support a general conclusion.

## First reference cases

| Case id | Input | What it checks | Reference |
| --- | --- | --- | --- |
| `aapl-name-and-ticker` | `Apple Inc.` and `AAPL` | Name and ticker resolve to the same listing | CIK `0000320193` |
| `unknown-zzzz` | `ZZZ_TEST` or `NoSuchTicker` | Unknown company is rejected | Lookup error |
| `ambiguous-alphabet` | `Alphabet` | Ambiguous name returns candidates | Share-class selection |
| `aapl-fy2024-fixture` | Recorded Apple FY2024 responses | Known revenue, income, cash flow and balance-sheet amounts | [Provider fixtures](../backend/tests/fixtures/README.md) |
| `missing-price` | Verified instrument with no usable close | Incomplete market data keeps supported facts and withholds valuation | Snapshot `issues` and unavailable `annual_pe` |

The FY2024 fixture reports net sales of 391,035, net income of 93,736 and operating income of 123,216, in millions of USD, from the [Apple FY2024 Form 10-K](https://www.sec.gov/Archives/edgar/data/320193/000032019324000123/aapl-20240928.htm), Item 8. Later cases should add a loss-making company and a filing-narrative question, then freeze snapshots before any four-mode comparison.
