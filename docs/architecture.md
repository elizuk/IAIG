# Architecture

## Current architecture

IAIG is a modular monolith. FastAPI (port 8000) and the CLI share backend acquisition logic. The CLI runs it in-process. `python -m app.cli QUERY --fundamental` gathers one snapshot and runs the single-agent Fundamental baseline without RAG. `python -m app.cli QUERY --plain` runs the plain LLM baseline with only the company name or ticker. Streamlit (8501) calls only `GET /health` over HTTP. Compose waits for Qdrant (loopback 6333) to become healthy, although startup and acquisition make no Qdrant connections.

FastAPI and the CLI share one logging format. Startup and provider failures log operation names and error codes. Model-call traces record the model, prompt revision, settings, latency and available token counts. API keys, the SEC contact header, prompt text and completion text are not written to logs. FastAPI initializes embedded SQLite and the `AnalysisHistory` table at startup. `GET /api/v1/status` checks SQLite connectivity and reports configuration presence for Qdrant, LLM, embeddings and market data. Acquisition runs on demand without storing snapshots or exposing an analysis endpoint. When `LLM_PROVIDER=openai`, completions call the OpenAI Responses API with `gpt-6.2-sol` by default. Startup still succeeds without an LLM key. Prompt templates live in [`app/prompts`](../backend/app/prompts/) as `{id}.v{n}.md`. Each completion can record the revision used, such as `uc1_system@v1`. Structured completions are validated against a Pydantic schema. Timeouts, refusals, incomplete responses and schema mismatches fail with an error code. LangSmith tracing remains deferred until evaluation; current traces stay in application logs.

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
    Facts -->|"Request or validation failed"| Output["Return AnalysisContext with available data and issues"]
    Normalize --> Output
```

### Technical decisions and trade-offs

- **LLM.** UC1 uses the OpenAI API with [`gpt-6.2-sol`](https://developers.openai.com/api/docs/models/gpt-6.2-sol). The model supports function calling and structured outputs, which the later agents need for financial tools, retrieval and schema-checked findings. OpenAI lists Sol as the balance of intelligence and cost for agent workloads: [$2 input and $10 output per million tokens](https://developers.openai.com/api/docs/pricing) at Standard short-context rates on 27 December 2026, with a 1.05M-token window. [`gpt-6.3-astra`](https://developers.openai.com/api/docs/models/gpt-6.3-astra) is the flagship at $8 / $40 and is unnecessary while calculations stay in Python. [`gpt-6.1-terra`](https://developers.openai.com/api/docs/models/gpt-6.1-terra) and [`gpt-6-luna`](https://developers.openai.com/api/docs/models/gpt-6-luna) are cheaper and faster, but they target efficient or high-volume tasks rather than multi-step investment synthesis. GPT-4.1 is deprecated and shuts down on 14 January 2027, before the project presentation. Tool calling for Sol uses the Responses API. Completions set `store` to false, `max_output_tokens` to 4096, `reasoning.effort` to `medium` and a 30-second timeout. GPT-6.2 Sol with reasoning does not accept a custom `temperature`, so the adapter omits it. Structured outputs use a strict JSON schema derived from the Pydantic model, then validate the parsed JSON again in Python. Each completion records latency and any token usage returned by the API. A missing key fails the completion and does not block startup. Embedding provider and model remain open until Phase 5.
- **Lookup.** The SEC catalog matches exact ticker, normalized exact name, then whole words. Ambiguous names return candidates for share-class selection. The process cache refreshes on demand after 24 hours, with a 60-second cooldown after failure. Stale matches remain usable after a failed refresh. Misses then report catalog unavailability.
- **Eligibility.** The latest original `10-K` in recent submissions must confirm common stock, ticker, exchange and incorporation in a US state or DC. Nasdaq spelling and US tier variants are accepted. Nasdaq BX and Stockholm remain distinct. Renames, unfamiliar venues and missing cover tags can prevent verification.
- **Annual P/E.** `annual_pe.inputs` retains positive or nonpositive `EarningsPerShareDiluted` in `USD/shares` from the selected 10-K. Only positive EPS and an explicitly unadjusted USD close on or after filing qualify. We require one plain common-stock or common-shares title on the cover, allowing other listings only for identifiable debt. This checks registered listings and cannot independently identify unlisted classes. [Massive split history](https://massive.com/docs/rest/stocks/corporate-actions/splits) must show no events from fiscal year-end through the close, inclusive. Splits, stock dividends or incomplete evidence suppress the multiple without changing other results. No EPS restatement or older filing fallback is attempted.
- **Market price.** Massive supplies a single unadjusted daily bar (`adjusted=false`) to preserve the quoted price. The New York session parser handles prior-evening 9 p.m. timestamps from the December 7, 2026 session onward. There is no independent exchange calendar, official-close check or freshness guarantee.
- **Partial results.** Requests run sequentially with a 10-second timeout and up to three attempts for timeouts, connection errors and HTTP 429 or 5xx. Authentication failures and invalid payloads are not retried. A handled market error still allows SEC Company Facts retrieval by CIK. Financial failure preserves any price. Consumers must inspect snapshot issues even after HTTP success.

### Errors and partial results

| Condition | HTTP behavior | CLI behavior |
| --- | --- | --- |
| Invalid input, no match or multiple matches | `422`, `404` or `409` respectively. A multiple-match result includes up to ten candidate listings. | Exit `2`. Lookup failures are JSON. Argument parsing errors print usage. |
| Catalog unavailable | `503` | JSON error and exit `1` |
| One listing found, acquisition incomplete | `200` with `issues` | Snapshot JSON and exit `1` |
| Acquisition complete | `200` with no issues or only freshness warnings | Snapshot JSON and exit `0` |
| Fundamental analysis complete | Not exposed over HTTP | Snapshot plus fundamental finding and exit `0` |
| Fundamental analysis incomplete, or the LLM is unavailable | Not exposed over HTTP | JSON error or partial finding and exit `1` |

Failed verification retains catalog identity and available cover evidence with an instrument issue, leaving instrument, price and facts unset or empty. After verification, an empty market response produces `no_price`, other market failures retain provider error codes, and failed financial retrieval produces `company_facts_unavailable`.

### Financial processing

`AnalysisContext` extends `CompanySnapshot` for both FastAPI and the CLI. One submissions response and one Company Facts response supply all years. `financial_facts` holds the latest year, `historical_facts` maps earlier reporting dates to facts, and `performance` contains margins and changes. Each `evidence_id` identifies a source location within the run. Consumers should inspect both `issues` and individual indicator reasons. LangGraph does not yet consume this context.

Issues retain their codes and add a category (missing, conflicting, stale or unsupported) and a date where applicable. Relative to the UTC acquisition date, a close older than seven calendar days or a latest fiscal year-end older than 15 months triggers a warning. These thresholds allow for market closures and annual filing delays. Warnings preserve values and alone do not change CLI exit status. Prior comparison years are exempt.

Normalizers reuse the SEC Company Facts payload. They select USD `FY` observations matching the original `10-K` accession, filing date and reporting end. Identical observations collapse. Conflicts are withheld and missing amounts stay absent. Later comparatives and restatements never fill gaps. Standard US-GAAP tag coverage excludes some issuer-specific disclosures, transition periods and other currencies.

#### Annual performance

Annual facts span 350–380 days. The normalizer flags mismatched periods and withholds income statement facts if they disagree among themselves. Cash flow inputs remain independently traceable. `select_annual_filings` keeps the supplied latest reporting date and up to two earlier distinct dates for that CIK. It uses supplied metadata without fetching archives. Identical references collapse. Competing originals leave an empty date with `ambiguous_filing`.

For each year, `calculate_cash_flow(facts, report_date)` subtracts nonnegative PP&E payments (`PaymentsToAcquirePropertyPlantAndEquipment`) from signed operating cash flow (`NetCashProvidedByUsedInOperatingActivities`). Only these exact tags qualify. Negative payments are flagged, never inverted. Free cash flow may be negative. Its margin is 100 × free cash flow / positive revenue. Inputs must share a fiscal period, USD unit and filing.

The latest snapshot returns both indicators in `cash_flow` when Company Facts is available. Missing or conflicting facts produce acquisition issues and a partial CLI result. Missing or nonpositive revenue leaves supported free cash flow intact. Historical normalization exposes the same inputs per date for separate calculation.

`normalize_historical_facts` maps each date to facts and issues. `calculate_historical_performance(history)` returns results newest first. Each date has the two margins from `calculate_profitability(snapshot)`, followed by three changes against the next older date when present. Three dates yield 12 indicators.

| Indicator | Calculation |
| --- | --- |
| Net profit margin, operating margin | Corresponding income × 100 / positive revenue (%) |
| Revenue growth YoY | (Current − previous revenue) × 100 / previous revenue (%). Current revenue must be nonnegative and previous revenue positive. |
| Net income change, operating income change | Current − previous amount (signed USD), including losses and zero |

Margins require matching annual periods and filing references. Comparisons retain both originals and require consecutive fiscal years, contiguous dates and reporting ends 350–380 days apart. A `nonconsecutive_periods` issue on the older date blocks that pair. No period is skipped to bridge a gap.

#### Financial health

`normalize_balance_sheet_facts` selects instant observations for the latest annual filing. Only equity may be negative. The snapshot service passes balances, limitations and the selected reporting date to `calculate_financial_health`. Each result requires one supported USD fact per input matching that date, with a common known fiscal year, accession, filing date and filing URL.

`CompanySnapshot.financial_health` contains four results in the order below when Company Facts is available. Otherwise the list is empty. Indicator limitations appear on each affected result and leave acquisition issues and CLI exit codes unchanged.

| Indicator | Calculation |
| --- | --- |
| Total debt (USD) | `ShortTermBorrowings` + `LongTermDebtCurrent` + `LongTermDebtNoncurrent` |
| Net debt (USD) | Total debt − `CashAndCashEquivalentsAtCarryingValue`. Negative values are valid. |
| Debt-to-equity (ratio) | Total debt / positive parent equity (`StockholdersEquity`) |
| Current ratio | `AssetsCurrent` / positive `LiabilitiesCurrent` |

Reported zero debt components count. Missing components block all three debt measures. The current ratio remains available when both current balances are supported. `CommercialPaper` is optional detail within short-term borrowing and cannot replace or supplement the aggregate. Paper exceeding the aggregate flags incompatible coverage. `LongTermDebt` overlaps both maturities. `Assets` and `Liabilities` remain separate balances, and total liabilities cannot substitute for debt.

Operating leases, separate finance leases and combined debt-and-lease tags are excluded to avoid overlap. Embedded leases cannot be isolated. Custom classifications can still leave debt coverage incomplete. See the [verified filing examples](../backend/tests/fixtures/README.md#balance-sheet-verification).

### Module responsibility map

| Module | Responsibility today |
| --- | --- |
| [`app/main.py`](../backend/app/main.py), [`app/config.py`](../backend/app/config.py) | FastAPI entry point, SQLite startup/shutdown and environment settings |
| [`app/api/routes.py`](../backend/app/api/routes.py), [`app/cli.py`](../backend/app/cli.py) | HTTP and console inputs, output serialization and mapping of application errors. The CLI can run fundamental analysis on one gathered snapshot. |
| [`app/services/company_catalog.py`](../backend/app/services/company_catalog.py) | Process-local SEC catalog cache and ticker/name matching |
| [`app/services/company_snapshot.py`](../backend/app/services/company_snapshot.py) | Select one listing, verify eligibility, gather data and assemble the snapshot |
| [`app/tools/http.py`](../backend/app/tools/http.py) | Bounded retries for transient SEC and Massive HTTP failures |
| [`app/tools/financial_tools.py`](../backend/app/tools/financial_tools.py) | Validated lookup of one calculated indicator from the current analysis context |
| [`app/tools/sec_edgar.py`](../backend/app/tools/sec_edgar.py) | Read the SEC catalog, recent submissions, selected filing HTML and raw Company Facts. Classify the instrument from filing tags. |
| [`app/tools/market_data.py`](../backend/app/tools/market_data.py) | Validate the unadjusted close and check for stock splits |
| [`app/services/financial_facts.py`](../backend/app/services/financial_facts.py) | Normalize annual, historical and point-in-time SEC facts |
| [`app/services/financial_calculator.py`](../backend/app/services/financial_calculator.py) | Cash flow, financial health, annual P/E, profitability and historical performance |
| [`app/models/schemas.py`](../backend/app/models/schemas.py) | Pydantic contracts for HTTP, acquisition, claims and placeholder agent outputs |
| [`app/database/`](../backend/app/database/) | SQLAlchemy engine, sessions and initial history schema. The snapshot and workflow do not write history. |
| [`app/workflows/`](../backend/app/workflows/), [`app/agents/`](../backend/app/agents/) | LangGraph scaffold. The Fundamental agent interprets one `AnalysisContext`. Market, Risk, Reviewer and Decision remain placeholders. The workflow still accepts a subject and does not yet pass a snapshot. |
| [`app/prompts/`](../backend/app/prompts/) | Versioned prompt templates and the active revision of each prompt |
| [`app/services/llm_provider.py`](../backend/app/services/llm_provider.py), [`app/rag/`](../backend/app/rag/) | OpenAI completion adapter with structured-output validation and secret-free call traces, plus placeholders for embeddings, ingestion and retrieval |
| [`frontend/app.py`](../frontend/app.py) | Streamlit connectivity screen |

### Data contracts

Dates serialize as ISO dates and Decimal values as JSON strings. Session, reporting, filing and gathering dates refer to distinct events.

| Model | Contract |
| --- | --- |
| `CompanyListing`, `CompanyIdentity` | Both carry issuer name and ten-digit SEC CIK with leading zeros. The lookup route returns the listing with ticker and exchange. |
| `FilingReference` | Form, accession, filing and reporting dates, primary document URL and CIK. |
| `InstrumentVerification`, `InstrumentIdentity` | Cover classification, title, venue, jurisdiction and evidence. A confirmed title still needs eligibility checks before emitting ticker, exchange and `common_stock`. |
| `ClosingPrice` | Ticker, positive finite USD close, New York session date and provider evidence without API keys. |
| `CompanySnapshot`, `DataIssue` | UTC gathering time, issuer, listing, optional verification, instrument and price, annual facts and issues. Issues carry component, code, message and optional metric. |
| `Evidence` | Source and URL with optional accession, filing date and locator. SEC facts identify Item 8 and the XBRL tag. |
| `FinancialFact`, `BalanceSheetFact` | Finite USD amount, metric and evidence. Annual facts carry start, end, fiscal year and `FY`. Balances carry `report_date` and fiscal year when known. |
| `FinancialIndicator` | Metric, formula, unit (`%`, `USD` or `ratio`), candidate facts with evidence and identifiable dates. Point balances use only `period_end`. Comparisons add comparison dates and list current inputs first. Available results have finite Decimal values. Unavailable results have null values and reasons. |
| `AnalysisRequest` | Company name or ticker. `context` carries the shared `AnalysisContext` once acquisition has produced one. |
| `Claim`, `AgentFinding` | A claim is a fact, interpretation or scenario. Facts cite one or more `ev_` evidence ids from the same run. After fundamental analysis, Python marks a claim `verified` or `unverified`. A number that does not match a supplied fact or available indicator is unverified. Placeholder agents still return an empty list. |
| `FundamentalAnalysis` | Structured fundamental summary and claims returned by the model and validated before the finding is built. |

## Target architecture

The [UC1 specification](uc1.md) defines the user problem, the role of GenAI, and the report. The backend is intended to gather one consistent snapshot per analysis and compute metrics in Python. The existing LangGraph runs Fundamental, Market and Risk in parallel, then Reviewer, then Decision. The target is for those stages to consume shared evidence and produce a sourced report that the application can save and display.

Relevant filings are intended to be retrieved and indexed on demand. Completions can already call OpenAI `gpt-6.2-sol` through `LLMProvider`, record a versioned prompt revision and validate structured outputs. Embeddings, ingestion and retrieval remain placeholders. The embedding provider and model remain open. The Fundamental agent loads `uc1_system` and `fundamental_analysis` and sends the supplied facts, indicators and data-quality issues to the model. It may call `get_financial_indicator` for one already calculated metric. Arguments are validated before lookup, and one analysis may make at most three tool calls. Numerical claims are then checked against the snapshot facts and available indicators. Without a context it withholds the assessment and does not call the model. Market, Risk, Reviewer and Decision do not yet load prompts. The workflow does not yet pass a snapshot. The CLI keeps the plain LLM mode and the single-agent mode without RAG for later comparison. Evaluated runs use the [shared output format](evaluation.md). Automated tests mock OpenAI responses and cover complete and incomplete fundamental snapshots. They do not call a live model.
