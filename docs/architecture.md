# Architecture

## Current architecture

IAIG is a modular monolith. FastAPI and the in-process CLI share acquisition. Streamlit checks only `GET /health`. FastAPI initializes SQLite and the history table. The status route checks SQLite and configuration presence. Compose waits for Qdrant, though acquisition needs neither Qdrant nor an LLM key. See [startup and CLI usage](../README.md#start-with-docker-compose).

FastAPI and CLI logs share a format. Model calls record settings, [prompt revision](../backend/app/prompts/), latency, available token counts even on validation failure, and safe error codes. Validation diagnostics identify the schema, sanitized field paths and error types. Logs exclude prompts, outputs, credentials and SEC contact headers. LangSmith is deferred.

### Company acquisition workflow

```mermaid
flowchart TD
    Resolve["GET /api/v1/companies/resolve"] --> Catalog["CompanyCatalog · SEC listings"]
    API["GET /api/v1/companies/snapshot"] --> Service["CompanySnapshotService"]
    CLI["python -m app.cli"] --> Service
    Service --> Catalog
    Catalog --> Match{"Exactly one listing?"}
    Match -->|"No or catalog unavailable"| Error["Lookup error"]
    Match -->|"Yes · resolve endpoint"| Listing["CompanyListing"]
    Match -->|"Yes · snapshot"| Verify["SEC submissions and latest original 10-K cover"]
    Verify --> Eligible{"Common stock, matching exchange and US incorporation confirmed?"}
    Eligible -->|"No or filing unavailable"| Early["Return snapshot with listing and instrument issue"]
    Eligible -->|"Yes"| Market["Massive previous-day close by ticker"]
    Market --> Facts["SEC Company Facts by CIK"]
    Facts -->|"Payload available"| Normalize["Calculate annual performance and latest indicators, checking splits for eligible P/E inputs"]
    Facts -->|"Request or validation failed"| History{"History requested and close available?"}
    Normalize --> History
    History -->|"Yes"| Daily["Check adjusted daily history and calculate supported indicators"]
    History -->|"No"| Output["Return AnalysisContext with available data and issues"]
    Daily --> Output
```

### Technical decisions and trade-offs

- **LLM.** The OpenAI Responses adapter uses the [configured development model](../README.md) for tool calling and structured synthesis. Python handles arithmetic. Requests use medium reasoning, a 4096-token output limit, a 30-second timeout and no temperature or automatic retries. [Initial comparisons](evaluation.md#automated-results) measured latency and token use. Full UC1 quality and [cost](https://developers.openai.com/api/docs/pricing) remain open.
- **Lookup.** The SEC catalog matches exact ticker, normalized exact name, then whole words. Ambiguous names return candidates for share-class selection. The process cache refreshes on demand after 24 hours, with a 60-second cooldown after failure. Stale matches remain usable after a failed refresh. Misses then report catalog unavailability.
- **Eligibility.** The latest original `10-K` in recent submissions must confirm common stock, ticker, exchange and incorporation in a US state or DC. For a repeated symbol, separate contexts with an explicit coupon, debt title and maturity year can be excluded only on the same exchange. One unambiguous context must remain. Nasdaq spelling and US tier variants are accepted. Nasdaq BX and Stockholm remain distinct. Renames, unfamiliar venues and missing cover tags can prevent verification.
- **Annual P/E.** `annual_pe.inputs` retains positive or nonpositive `EarningsPerShareDiluted` in `USD/shares` from the selected 10-K. Only positive EPS and an explicitly unadjusted USD close on or after filing qualify. We require one plain common-stock or common-shares title on the cover, allowing other listings only for identifiable debt. This checks registered listings and cannot independently identify unlisted classes. [Massive split history](https://massive.com/docs/rest/stocks/corporate-actions/splits) must show no events from fiscal year-end through the close, inclusive. Splits, stock dividends or incomplete evidence suppress the multiple without changing other results. No EPS restatement or older filing fallback is attempted.
- **Market price.** The snapshot uses Massive's unadjusted close to preserve the quoted price. The New York session parser handles prior-evening 9 p.m. timestamps from the December 7, 2026 session onward. There is no independent exchange calendar, official-close check or freshness guarantee.
- **Daily history.** `get_series` returns split-adjusted USD closes and optional fractional volume in strictly increasing session order. One Evidence reference covers the requested inclusive range and results. Empty ranges return `None`. Invalid or paginated responses fail. Sessions may be absent, including at either boundary.
- **Partial results.** Requests run sequentially with a 10-second timeout and up to three attempts for timeouts, connection errors and HTTP 429 or 5xx. Authentication failures and invalid payloads are not retried. A handled market error still allows SEC Company Facts retrieval by CIK. Financial failure preserves any price. Consumers must inspect snapshot issues even after HTTP success.

### Errors and partial results

| Condition | HTTP behavior | CLI behavior |
| --- | --- | --- |
| Invalid input, no match or multiple matches | `422`, `404` or `409` respectively. A multiple-match result includes up to ten candidate listings. | Exit `2`. Lookup failures are JSON. Argument parsing errors print usage. |
| Catalog unavailable | `503` | JSON error and exit `1` |
| One listing found, acquisition incomplete | `200` with `issues` | Snapshot JSON and exit `1` |
| Acquisition complete | `200` with no issues or only freshness warnings | Snapshot JSON and exit `0` |
| Standalone agent finding complete with no acquisition issues beyond freshness warnings | Not exposed over HTTP | Context plus finding and exit `0` |
| Incomplete acquisition, partial or unavailable finding, or model failure | Not exposed over HTTP | Context plus finding or JSON error and exit `1` |

Failed verification retains catalog identity and available cover evidence with an instrument issue, leaving instrument, price and facts unset or empty. After verification, an empty market response produces `no_price`, other market failures retain provider error codes, and failed financial retrieval produces `company_facts_unavailable`.

### Daily market indicators

Both acquisition methods default to `include_market_history=False`. The CLI enables history for `--market-history`, `--market` and `--risk`. After financial processing, a verified instrument and observed close allow one 400-calendar-day series request ending on that session, even if Company Facts failed. The ticker, currency, adjustment flag, final session and exact closing value must agree with the expected basis and observed price. Different adjustment bases can explain a price mismatch. Conflicts, empty history and provider failures add a market issue without changing the close or annual P/E.

`AnalysisContext.market_indicators` defaults to an empty list. Consistent history produces six results sharing series Evidence, even when some have insufficient data. These limitations stay on each indicator. Raw bars remain internal. Financial tools and Fundamental inputs are unchanged.

The standalone [market calculator](../backend/app/services/market_calculator.py) anchors percentages to the last observed session. Each result references the series Evidence and records its formula, actual dates, closing-price count and availability. Unsupported values remain null with a reason.

Price returns compare two closes. Subtract one, three or twelve calendar months, clamping to month-end, then select the latest close on or up to seven days before that date. The one-year window includes that starting close. Volatility uses the sample standard deviation of consecutive simple returns annualized by √252. Maximum drawdown is the worst percentage change from a running closing peak.

Current drawdown compares the final close with the highest close in the inclusive trailing 364 days. An earlier close can establish coverage but cannot set the high. All three window metrics require coverage at the start, at least 240 closes and no gap over seven calendar days, including across the start boundary. These checks cannot guarantee exchange-calendar completeness. Endpoint returns remain independent of interior gaps.

### Financial processing

`AnalysisContext` extends `CompanySnapshot` with historical facts and annual performance. One submissions response and one Company Facts payload supply all years. Inspect both `issues` and individual indicator reasons.

Issues retain their codes and add a category (missing, conflicting, stale or unsupported) and a date where applicable. Relative to the UTC acquisition date, a close older than seven calendar days or a latest fiscal year-end older than 15 months triggers a warning. These thresholds allow for market closures and annual filing delays. Warnings preserve values and alone do not change CLI exit status. Prior comparison years are exempt.

Normalizers reuse the SEC Company Facts payload. They select USD `FY` observations matching the original `10-K` accession, filing date and reporting end. Identical observations collapse. Conflicts are withheld and missing amounts stay absent. Later comparatives and restatements never fill gaps. Standard US-GAAP tag coverage excludes some issuer-specific disclosures, transition periods and other currencies.

#### Annual performance

Annual facts span 350–380 days. The normalizer flags mismatched periods and withholds income statement facts if they disagree among themselves. Cash flow inputs remain independently traceable. `select_annual_filings` keeps the supplied latest reporting date and up to two earlier distinct dates for that CIK. It uses supplied metadata without fetching archives. Identical references collapse. Competing originals leave an empty date with `ambiguous_filing`.

For each year, `calculate_cash_flow(facts, report_date)` subtracts nonnegative PP&E payments (`PaymentsToAcquirePropertyPlantAndEquipment`) from signed operating cash flow (`NetCashProvidedByUsedInOperatingActivities`). Only these exact tags qualify. Negative payments are flagged, never inverted. Free cash flow may be negative. Its margin is 100 × free cash flow / positive revenue. Inputs must share a fiscal period, USD unit and filing.

The latest snapshot returns both indicators in `cash_flow` when Company Facts is available. Missing or conflicting facts produce acquisition issues and a partial CLI result. Missing or nonpositive revenue leaves supported free cash flow intact. Historical normalization exposes the same inputs per date for separate calculation.

Performance is newest first, with two margins per year and three changes per adjacent pair.

| Indicator | Calculation |
| --- | --- |
| Net profit margin, operating margin | Corresponding income × 100 / positive revenue (%) |
| Revenue growth YoY | (Current − previous revenue) × 100 / previous revenue (%). Current revenue must be nonnegative and previous revenue positive. |
| Net income change, operating income change | Current − previous amount (signed USD), including losses and zero |

Margins require matching annual periods and filing references. Comparisons retain both originals and require consecutive fiscal years, contiguous dates and reporting ends 350–380 days apart. A `nonconsecutive_periods` issue on the older date blocks that pair. No period is skipped to bridge a gap.

#### Financial health

Only equity may be negative among latest annual balances. Calculations require one USD fact per input with matching date, known fiscal year, accession, filing date and URL. Without Company Facts, financial health is empty. Individual indicator limitations alone leave acquisition issues and snapshot exit codes unchanged.

| Indicator | Calculation |
| --- | --- |
| Total debt (USD) | `ShortTermBorrowings` + `LongTermDebtCurrent` + `LongTermDebtNoncurrent` |
| Net debt (USD) | Total debt − `CashAndCashEquivalentsAtCarryingValue`. Negative values are valid. |
| Debt-to-equity (ratio) | Total debt / positive parent equity (`StockholdersEquity`) |
| Current ratio | `AssetsCurrent` / positive `LiabilitiesCurrent` |

Reported zero debt components count. Missing components block all three debt measures. The current ratio remains available when both current balances are supported. `CommercialPaper` is optional detail within short-term borrowing and cannot replace or supplement the aggregate. Paper exceeding the aggregate flags incompatible coverage. `LongTermDebt` overlaps both maturities. `Assets` and `Liabilities` remain separate balances, and total liabilities cannot substitute for debt.

Operating leases, separate finance leases and combined debt-and-lease tags are excluded to avoid overlap. Embedded leases cannot be isolated. Custom classifications can still leave debt coverage incomplete. See the [verified filing examples](../backend/tests/fixtures/README.md#balance-sheet-verification).

### 10-K document processing

The backend's `gather_with_document` returns the snapshot and the same latest original 10-K used for eligibility and annual normalization. An unavailable or unconfirmed filing yields no document. HTML stays outside CLI and API responses. The [document pipeline](../backend/app/rag/pipeline.py) runs separately on that in-memory document.

BeautifulSoup keeps visible inline XBRL text and table rows. Heading rules extract Item 1 (Business), 1A (Risk Factors) and 7 (Management’s Discussion and Analysis) up to the next item. Missing or unbounded sections are omitted. No usable section raises an error. Repeated headers and contents entries are filtered heuristically. Unusual headings, CSS visibility and complex table layouts can still cause omissions or noise. Treat passages as untrusted text.

Chunks stay within one section and prefer paragraph and sentence breaks at 301–450 words, with 30 words of overlap. Short tails and hard splits are possible. Each chunk carries the filing reference, normalized passage and zero-based section index and word offset. Evidence cites the primary URL, accession, filing date, item and one-based inclusive word range in the extracted body. Stable IDs depend on issuer, accession, item, offset and text.

### 10-K indexing

The backend can explicitly pass the selected document to [`ingest_document`](../backend/app/rag/ingestion.py). OpenAI [`text-embedding-3-small`](https://developers.openai.com/api/docs/guides/embeddings) keeps per-token costs low for English SEC filings and reuses existing HTTP and authentication conventions. The MVP needs no local model service. Requests batch up to 32 passages. The shared Qdrant `documents` collection is created on demand with 1536-dimensional cosine vectors. Incompatible collections fail without replacement.

Each filing has a stable UUID and a vectorless point recording its active version and chunk count. The version covers filing metadata, HTML, embedding provider and model, dimensions, chunk settings and processing revision. Bump that revision when extraction or payload semantics change. Matching versions with a confirmed count skip processing and embedding.

Chunk UUIDs include the version and original chunk ID. Publication follows confirmed writes and an exact count. Interrupted replacements leave the prior version available. Retries may repeat embedding costs. Old and partial points remain stored. The MVP assumes one writer per filing.

### 10-K retrieval

[`QdrantRetriever.search(query, document, limit=5)`](../backend/app/rag/retriever.py) takes a nonblank query, the trusted `IngestionResult` and a limit of 1–10. Pass the result of explicit ingestion after processing changes. Revision 2 fixes inline item references. Search never downloads or reindexes filings.

Before embedding, search checks the published version, vector count and provider/model compatibility. Qdrant filters by document ID, version, filing metadata (including CIK, accession, form and dates) and embedding configuration. Search rechecks publication after ranking and verifies chunk IDs and evidence locators and IDs against the stored payload. Missing, stale, incomplete or malformed data raise errors. A successful search can return an empty list.

Results contain untrusted passages and citations in descending cosine similarity. There is no relevance cutoff. [Human testing](../AGENTS_REPORT.md#human-corrections-and-limits) found topical matches that did not answer the question. Relevance and abstention need further evaluation.

### Module responsibility map

| Module | Responsibility today |
| --- | --- |
| [`app/main.py`](../backend/app/main.py), [`app/config.py`](../backend/app/config.py) | FastAPI entry point, SQLite startup/shutdown and environment settings |
| [`app/api/routes.py`](../backend/app/api/routes.py), [`app/cli.py`](../backend/app/cli.py) | HTTP and console inputs, output serialization and mapping of application errors. Standalone agent execution is CLI-only. |
| [`app/services/company_catalog.py`](../backend/app/services/company_catalog.py) | Process-local SEC catalog cache and ticker/name matching |
| [`app/services/company_snapshot.py`](../backend/app/services/company_snapshot.py) | Select one listing, verify eligibility, gather data and assemble the snapshot |
| [`app/tools/http.py`](../backend/app/tools/http.py) | Bounded retries for transient SEC and Massive HTTP failures |
| [`app/tools/financial_tools.py`](../backend/app/tools/financial_tools.py) | Validated lookup of one calculated indicator from the current analysis context |
| [`app/tools/sec_edgar.py`](../backend/app/tools/sec_edgar.py) | Read the SEC catalog, recent submissions, selected filing HTML and raw Company Facts. Classify the instrument from filing tags. |
| [`app/tools/market_data.py`](../backend/app/tools/market_data.py) | Validate the unadjusted close and adjusted daily history, and check for stock splits |
| [`app/services/financial_facts.py`](../backend/app/services/financial_facts.py) | Normalize annual, historical and point-in-time SEC facts |
| [`app/services/financial_calculator.py`](../backend/app/services/financial_calculator.py) | Cash flow, financial health, annual P/E, profitability and historical performance |
| [`app/services/market_calculator.py`](../backend/app/services/market_calculator.py) | Price returns, historical volatility and closing-price drawdowns |
| [`app/models/schemas.py`](../backend/app/models/schemas.py) | Pydantic contracts for HTTP, acquisition, claims and placeholder agent outputs |
| [`app/database/`](../backend/app/database/) | SQLAlchemy engine, sessions and initial history schema. The snapshot and workflow do not write history. |
| [`app/workflows/`](../backend/app/workflows/), [`app/agents/`](../backend/app/agents/) | The [LangGraph workflow](#shared-analysis-workflow) acquires one context for parallel Fundamental, Market and Risk analysis. Reviewer and Decision remain placeholders. |
| [`app/prompts/`](../backend/app/prompts/) | Versioned prompt templates and the active revision of each prompt |
| [`app/services/llm_provider.py`](../backend/app/services/llm_provider.py) | OpenAI structured completions and call traces |
| [`app/rag/`](../backend/app/rag/) | 10-K processing, embeddings, versioned indexing and filing-scoped dense retrieval |
| [`frontend/app.py`](../frontend/app.py) | Streamlit connectivity screen |

### Data contracts

[Shared schemas](../backend/app/models/schemas.py) serialize dates as ISO dates and Decimals as strings. CIKs retain ten digits. The issuer and exchange listing are distinct. A confirmed cover classification still needs eligibility checks. Price session, fiscal period, filing date and UTC gathering time have different meanings.

Evidence IDs identify source locations within the run. SEC facts include accession, filing date, URL, Item 8 and XBRL tag. Indicators retain formulas, units, periods and input evidence even when unavailable. Comparisons list current inputs first. Unavailable results carry a reason and a null value.

The shared verifier accepts `MetricAnalysis` selections and claims. `metric_lookup(context, include_market=True)` adds market keys scoped to the run, metric and both calculation dates. Conflicting results for one key are excluded. Fundamental keeps the financial-only default and its existing structured output schema.

Python-generated market facts retain the exact percentage result and series Evidence. Interpretations can combine financial and market references and cite shared sources once. They remain unchecked. Unavailable indicators supply limitations and cannot verify figures.

Only Python can verify numerical facts. Model prose with valid structured references remains `unchecked`. The [verifier](../backend/app/services/claim_verification.py) flags common dollar and USD amounts, percentages, x multiples and basis points for review. Each affected statement gets one limitation identifying its one-based position in the returned claims or its risk number and field. A warning prevents `complete` status. Invalid references still fail independently.

The detector can flag supported amounts and miss bare numbers or written quantities. It leaves identifiers, inline citations and fiscal labels untouched. The future Reviewer must check periods, quantities, attribution and reasoning against the actual evidence.

### Fundamental prototype

Both Fundamental variants send one compact snapshot with metric names, availability, units and relevant reporting, comparison and market dates. Each analysis maps short aliases (`m01`, …) to canonical keys scoped by CIK, ticker, acquisition time, metric and dates. All turns share the mapping. Schema enums constrain `selected_metrics` and claim-level `metric_refs` (empty arrays when no metrics exist). Python translates aliases before verification and rejects unknown references without guessing periods. Findings retain canonical keys for resolved results. Both variants allow three `get_financial_indicator` calls by metric name for the latest formula, inputs and limitations.

`--fundamental-rag` offers [document search](../backend/app/tools/document_search.py) only for the verified 10-K from `gather_with_document`. The adapter forces that function on the initial eligible turn. The model chooses the question and may request one further search. The first search indexes or reuses the filing. Queries share the same version and duplicates skip embedding. Each returns up to three untrusted passages. The finding retains source locators, version, reuse, call count and limitations without passage text. Missing filings, failed searches, empty matches and missing citations are reported separately.

Budgets span turns. Invalid arguments consume a slot. Each excess call receives `tool_limit` under its own call ID while other permitted calls run. After exhaustion or the turn cap, the agent requests a structured answer without tools. This bounds model requests to four for the baseline and six with retrieval.

Each turn requests strict `FundamentalAnalysis` output alongside tools. With `store=false`, the agent replays all [response items](https://developers.openai.com/api/docs/guides/reasoning/), including encrypted reasoning, before matching tool outputs by call ID. The adapter rejects refusals, incomplete turns and malformed results. Pydantic validates final JSON. Only Python assigns [claim verification](../backend/app/services/claim_verification.py).

Python resolves each distinct selected or cited key against the original objects. Financial facts retain the exact `result`, including available formulas, periods, inputs and evidence. Only the display statement rounds values, using two decimal places, billions for large USD amounts and extra precision for tiny values. Annual P/E includes the dated close, diluted EPS and the split check as supporting metadata.

- `verified` identifies Python-generated financial facts with available results and sources.
- `unchecked` identifies model prose with valid references. Python derives financial citations. The model must cite returned passage IDs for documentary facts and premises. Relevance, causality and completeness still require review.
- `unverified` flags absent, ambiguous or unknown references and other failures of evidence requirements. Other valid selections survive.

Selected or cited unavailable indicators share one entry per reason in `fundamental.limitations`. Python replaces qualitative explanations based solely on these indicators with snapshot metadata. They cannot support figures. Data gaps and rejected excess calls make results partial but allow a labeled model summary.

Unsupported claims or a detected quantity in the summary trigger a deterministic fallback with up to four verified results, preferring recent periods across distinct financial areas. Incomplete retrieval or no verified facts also suppress the model summary. The selected filing's fiscal year remains available to the model when matching annual facts agree.

### Standalone Market agent

The [Market agent](../backend/app/agents/market_agent.py) interprets overlapping price returns, historical volatility, closing drawdowns and annual valuation context. It needs a sourced market indicator or annual P/E with at least one supported operating result. Otherwise it returns `unavailable` without a model call.

One structured call receives the company and listing, dated close, six market metrics when present, annual P/E, the latest two revenue growth and net income changes, three operating margins and relevant issues. It uses no tools or retrieval. Only offered aliases can support facts.

The summary must repeat an unchecked interpretation citing market or P/E evidence. An unverified claim or a detected quantity in the summary suppresses it.

Each supported area needs an `unchecked` interpretation citing a return for performance, volatility or drawdown for market risk, or annual P/E together with revenue growth, net income change or operating margin for valuation. One interpretation can cover several areas. Facts and scenarios do not count. Omissions make the finding partial. These checks establish reference coverage only. They cannot establish whether the reasoning follows from the cited metrics.

### Standalone Risk agent

The [active Risk prompt](../backend/app/prompts/risk_analysis.v2.md) is `uc1_system@v1+risk_analysis@v2`, accepted after [standalone evaluation](evaluation.md#standalone-risk-agent).

The [Risk agent](../backend/app/agents/risk_agent.py) uses up to 16 observations covering operating trends, cash flow, liquidity, leverage, annual P/E, volatility and closing drawdowns. With an eligible original 10-K the first search is required and a second is optional. Only document search is offered, with three passages per search and at most three model requests. Without a filing the agent can use metrics alone. Without supported indicators it can use filing evidence alone.

`RiskAnalysis` accepts up to five ordered exposures or an empty list. Each interpretation and optional scenario carries its own metric aliases and passage IDs. After alias resolution, `verify_risks` returns shared metric facts, ordered `RiskItem` entries and limitations for `RiskFinding`. Business and external interpretations require a retrieved passage. Financial and market interpretations can rely on metrics alone.

Reviewer and Decision should use only `verified` facts. Consider an assessment only with an `unchecked` interpretation and a scenario only when both statements are `unchecked`. These judgments still need semantic review. `UNKNOWN` means an identified exposure has uncertain downside materiality. Missing data alone belongs in limitations. An omitted interpretation removes its risk. An `unverified` interpretation remains inspectable without its scenario and cannot support a summary. A rejected scenario leaves its interpretation intact. Decision assigns overall investment risk.

Python copies the first unchecked interpretation without a quantitative warning into the labelled summary. If all usable interpretations carry warnings, the summary is withheld and the finding stays `partial`. Relevant data gaps, rejected statements or incomplete retrieval also make a usable finding `partial`. Missing context or no usable evidence skips the model. Both cases and an analysis without supported risks return `unavailable`. Check both finding and retrieval limitations.

### Shared analysis workflow

The in-process [workflow](../backend/app/workflows/investment_workflow.py) calls `gather_with_document(subject, include_market_history=True)` once per invocation. Lookup failures stop the graph. Otherwise `InvestmentState` holds the original query, one `AnalysisContext` with any data gaps and the matching 10-K or `None`. Each branch builds an `AnalysisRequest` with the same context. Treat both inputs as read-only.

LangGraph runs three branches in parallel. Each agent builds its own model input and retains its standalone validation and call limits. Invoking the graph can contact live providers.

| Branch | Snapshot inputs | Tool budget | Max model calls |
| --- | --- | --- | ---: |
| [Fundamental](#fundamental-prototype) | Financial facts, indicators, dated close and annual P/E | 3 × `get_financial_indicator` | 4 |
| [Market](#standalone-market-agent) | Dated close, returns, volatility, drawdowns, annual P/E and operating trends | None | 1 |
| [Risk v2](#standalone-risk-agent) | Operating, cash flow, liquidity, leverage, valuation and market risk indicators | 2 × `search_company_documents` for the eligible 10-K | 3 |

Only Risk receives the filing. Keeping Fundamental RAG off avoids duplicate searches and preserves the [single-writer assumption](#10-k-indexing) within a run while we assess whether a second reader adds useful evidence.

**Bounds.** The fixed graph runs acquisition, parallel analysis, review and decision in four steps with a LangGraph recursion limit of five including termination. Each branch runs once, so existing agent limits allow at most eight logical model requests. SEC and Massive GETs use 10-second HTTP timeouts and up to three attempts for network errors, timeouts and HTTP 429/500/502/503/504. Model and embedding POSTs use 30-second HTTP timeouts without retries. Embedding batches are separate from model calls. Qdrant uses client defaults. These bounds provide no end-to-end deadline.

**Outcomes.** Branches preserve complete, partial and unavailable or insufficient-data findings. Retrieval gaps remain agent limitations. Model configuration, request and output failures produce a typed `failed` finding with a safe reason and no claims. Unexpected errors propagate. Reviewer receives all three outcomes once, then Decision remains undecided. Both are placeholders. `analysis_status` is `failed` if all branches failed, `complete` if all completed fully, `partial` if some analysis remains and `unavailable` otherwise.

**Measurements.** Each branch scopes its own [observations](../backend/app/observations.py) and restores the caller's context. `executions` is keyed by agent and holds status, elapsed seconds, attempted model calls, tool requests by name (including rejections), embedding calls, token totals and any safe failure category. Missing or incomplete token totals stay null. Detailed traces stay outside graph state. [Offline tests](../backend/tests/test_workflow_integration.py) check overlap and isolation through failures. The [live baseline](evaluation.md#integrated-analytical-workflow) predates failure isolation. Standalone CLI modes remain independent.

## Target architecture

Fundamental, Market and Risk findings are intermediate inputs for Reviewer and Decision. Prioritize accurate facts, traceable evidence and relevant relationships. Keep enough reasoning, uncertainty and limitations to assess each claim. Repetition consumes downstream context and increases cost. End-user readability is secondary here. Decision and the presentation layer will turn reviewed findings into a concise, accessible report.

The Fundamental agent selects and interprets metrics that Python calculates and verifies. Retrieved 10-K passages supply company-specific context. Citation checks establish passage identity but cannot verify the interpretation. Future Reviewer tests will examine [unsupported interpretations and inconsistent conclusions](evaluation.md#where-reasoning-failed).

Cross-agent evidence checks, synthesis and saved [UC1 reports](uc1.md#target-report) remain planned. See the [roadmap](../plan.md) and [comparative runner](evaluation.md).
