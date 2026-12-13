# Architecture

## Current architecture

IAIG is a modular monolith. FastAPI owns business logic and provider access, so the HTTP and console entry points share acquisition behavior. Compose publishes the backend on port 8000, Streamlit on 8501 and Qdrant on loopback port 6333. Streamlit calls only `GET /health` over HTTP. The CLI calls the acquisition service directly in its own process.

FastAPI initializes SQLite on startup, including the `AnalysisHistory` table. SQLite runs inside the backend process. Compose waits for Qdrant's health check before starting the backend. The backend does not open a Qdrant connection during startup or acquisition. `GET /api/v1/status` runs a SQLite connectivity check and reports whether the Qdrant, LLM, embedding and market-data settings are present.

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
    Facts -->|"Payload available"| Normalize["Normalize annual USD facts for selected 10-K"]
    Facts -->|"Request or validation failed"| Output["Return snapshot with available data and issues"]
    Normalize --> Output
```

The market and financial requests run sequentially after verification. A handled market error still leads to the Company Facts request. If Company Facts cannot be fetched, the service skips normalization and returns the price, if available, with a financial-data issue.

### Historical annual facts

The standalone helpers in [financial_facts.py](../backend/app/services/financial_facts.py) use the caller's selected latest original `10-K` and supplied SEC filing metadata. `select_annual_filings` keeps that reporting date and up to two earlier distinct dates for the same CIK, newest first. Only original `10-K` filings qualify. Identical references collapse. Distinct references for the same date, including the starting date, leave that date in the three-period window with an `ambiguous_filing` issue and no facts.

`normalize_historical_facts` returns a mapping from reporting date to a pair of fact and issue lists. It runs the existing annual normalizer on one shared Company Facts payload for each unambiguous filing. Revenue, net income and operating income retain their original USD amounts, fiscal dates, fiscal year and filing evidence. Later comparative disclosures and restatements are never applied, even to fill missing values.

Missing years remain gaps. The older period receives `nonconsecutive_periods` if end dates are outside 350–380 days apart, the newer period does not start the next day, or fiscal years do not advance by one. Start dates and fiscal years are checked only when facts establish them. Incomplete evidence cannot establish comparability. Coverage depends on supplied metadata and supported annual tags. These helpers fetch no archives and leave snapshot, CLI, API and profitability calculations unchanged.

### Latest annual balance sheet

The standalone `normalize_balance_sheet_facts(payload, filing)` uses the caller's latest selected original 10-K and existing Company Facts payload. It returns an ordered list of `BalanceSheetFact` objects and a dictionary of limitation messages keyed by balance sheet metric. The dictionary is separate from snapshot issues. Acquisition, the CLI and the API do not invoke this function.

Only `FY` USD observations without a start date qualify. Form, accession, filing date and reporting end date must match the selected original filing. Identical observations collapse. Conflicting values or fiscal years for a concept are withheld. Missing amounts remain absent. A reported zero is valid, and only equity may be negative.

| Balance | Supported US-GAAP concepts |
| --- | --- |
| Total and current assets | `Assets`, `AssetsCurrent` |
| Total and current liabilities | `Liabilities`, `LiabilitiesCurrent` |
| Equity attributable to the parent | `StockholdersEquity` |
| Cash and cash equivalents, excluding separate marketable securities | `CashAndCashEquivalentsAtCarryingValue` |
| Short-term financing | `ShortTermBorrowings` and optional `CommercialPaper` detail |
| Current maturities and remaining noncurrent term debt | `LongTermDebtCurrent`, `LongTermDebtNoncurrent` |

Interest-bearing debt coverage requires short-term borrowings and both term debt components. Commercial paper can be included in short-term borrowings. Never add it to that aggregate or use it alone to establish full coverage. The normalizer ignores `LongTermDebt` because it overlaps the two maturity components. Total liabilities include nonfinancial obligations and cannot substitute for debt. Missing components, inconsistent debt years or commercial paper exceeding the broader balance generate limitations while available source facts remain visible.

Operating leases are excluded. The MVP also omits separately tagged finance leases and combined debt-and-finance-lease concepts because they cannot reliably be combined with debt-only balances. Embedded lease amounts cannot be isolated here. Custom tags and issuer-specific classifications can leave coverage incomplete even when all supported tags exist. No debt totals or ratios are calculated. See the [verified filing examples](../backend/tests/fixtures/README.md#balance-sheet-verification).

### Financial calculator

[`calculate_profitability(snapshot)`](../backend/app/services/financial_calculator.py) is implemented as a standalone Python function. The CLI, API and analytical workflow do not yet call it. It reads one snapshot without requiring a closing price and returns net profit margin followed by operating margin. Each calculation divides the corresponding income by positive revenue and multiplies by 100 using Decimal arithmetic.

Each margin requires exactly one fact per input with matching USD units, fiscal dates, fiscal year, annual period, accession number, filing date and filing URL. Missing, duplicate or incompatible inputs affect only the margins that depend on them. Zero income and losses are valid.

`calculate_historical_performance(history)` accepts the output of `normalize_historical_facts` directly. This standalone function is also outside the CLI, API and analytical workflow. It returns a flat list of indicators, newest reporting date first. Each date has two margins in the order above. Each date except the oldest also has three comparisons against the next older date, in the order below. Three periods produce 12 results.

| Metric | Formula | Unit |
| --- | --- | --- |
| `revenue_growth_yoy` | (current revenue − previous revenue) × 100 / previous revenue | % |
| `net_income_change` | current net income − previous net income | USD |
| `operating_income_change` | current operating income − previous operating income | USD |

Each comparison requires one annual USD fact per side with the expected reporting date, a 350–380 day span and a documented accession number and filing date. Each side retains its own original filing. Fiscal years must advance by one, the newer year must start the day after the older year ends, and reporting dates must be 350–380 days apart. A `nonconsecutive_periods` issue on the older date blocks that pair. The calculator never skips an incomplete year to find a replacement.

Revenue growth requires positive previous revenue and nonnegative current revenue. A fall to zero is −100% growth and leaves current margins unavailable. Income changes are signed dollar differences across profits, losses and zero. Unsupported calculations retain their dates where known, candidate facts and a reason. Other calculations proceed independently.

### Module responsibility map

| Module | Responsibility today |
| --- | --- |
| [`app/main.py`](../backend/app/main.py), [`app/config.py`](../backend/app/config.py) | FastAPI entry point, SQLite startup/shutdown and environment settings |
| [`app/api/routes.py`](../backend/app/api/routes.py), [`app/cli.py`](../backend/app/cli.py) | HTTP and console inputs, output serialization and mapping of application errors |
| [`app/services/company_catalog.py`](../backend/app/services/company_catalog.py) | Process-local SEC catalog cache and ticker/name matching |
| [`app/services/company_snapshot.py`](../backend/app/services/company_snapshot.py) | Select one listing, verify eligibility, gather data and assemble the snapshot |
| [`app/tools/sec_edgar.py`](../backend/app/tools/sec_edgar.py) | Read the SEC catalog, recent submissions, selected filing HTML and raw Company Facts. Classify the instrument from filing tags. |
| [`app/tools/market_data.py`](../backend/app/tools/market_data.py) | Request and validate one unadjusted Massive daily close |
| [`app/services/financial_facts.py`](../backend/app/services/financial_facts.py) | Select, normalize and deduplicate facts for the chosen filing in Python |
| [`app/models/schemas.py`](../backend/app/models/schemas.py) | Pydantic contracts for HTTP, acquisition and placeholder agent outputs |
| [`app/database/`](../backend/app/database/) | SQLAlchemy engine, sessions and initial history schema. The snapshot and workflow do not write history. |
| [`app/workflows/`](../backend/app/workflows/), [`app/agents/`](../backend/app/agents/) | Executable LangGraph scaffold with placeholder findings. It currently accepts a subject and does not receive a snapshot. |
| [`app/services/llm_provider.py`](../backend/app/services/llm_provider.py), [`app/rag/`](../backend/app/rag/) | Interfaces and placeholders for completions, embeddings, ingestion and retrieval |
| [`frontend/app.py`](../frontend/app.py) | Streamlit connectivity screen |

### Data contracts

| Model | Contract |
| --- | --- |
| `CompanyListing`, `CompanyIdentity` | A listing links a name, ticker and exchange to the issuer's SEC Central Index Key (CIK), stored as a ten-digit string with leading zeros. The company identity holds the name and CIK for issuer-level requests. The lookup route returns the listing. |
| `FilingReference`, `InstrumentVerification` | The SEC client exposes form, accession number (the submission identifier), filing date, reporting date and primary document URL. The cover parser returns a classification with any title, exchange, incorporation jurisdiction and cover evidence it could establish. |
| `InstrumentIdentity` | A ticker, exchange and `common_stock` type appear only after the acquisition service accepts the cover evidence. The parser's `confirmed` status describes the title classification. The service also checks the exchange and incorporation. |
| `ClosingPrice` | The normalized quote contains the listing ticker, positive finite decimal close, USD currency, New York session date and provider evidence. The source URL identifies the endpoint and omits the key. |
| `FinancialFact` | A reported revenue, net income or operating income amount. The model carries USD, fiscal start and end dates, fiscal year, `FY` and filing evidence. The normalizer takes the raw SEC payload and the selected `FilingReference`. |
| `BalanceSheetFact` | A metric and finite Decimal USD balance at one `report_date`, the reported fiscal year when known, and filing evidence with the Item 8 XBRL concept. |
| `FinancialIndicator` | Margins and changes retain the formula, unit (`%` or `USD`), current fiscal dates and all candidate facts with evidence. Comparisons add `comparison_period_start` and `comparison_period_end` where known, with current inputs before previous inputs. An `available` result has a finite Decimal value. An `unavailable` result has a null value and a reason. |
| `Evidence` | Source name and URL, with optional accession number, filing date and locator. SEC financial facts point to Item 8 and the selected XBRL tag. |
| `CompanySnapshot`, `DataIssue` | The snapshot carries gathering time in UTC, the company and listing, optional instrument verification, instrument and price, a list of financial facts, and a list of issues. Each issue identifies its component, code and message, with an optional financial metric. |

Dates serialize as ISO dates and decimal amounts serialize as JSON strings. The session date, reporting period, filing date and gathering time refer to different events.

### Errors and partial results

The lookup endpoint returns a catalog listing on success. The snapshot endpoint and CLI also check eligibility and obtain provider data.

| Condition | HTTP behavior | CLI behavior |
| --- | --- | --- |
| Invalid input, no match or multiple matches | `422`, `404` or `409` respectively. A multiple-match result includes up to ten candidate listings. | Exit `2`. Lookup failures are JSON. Argument parsing errors print usage. |
| Catalog unavailable | `503` | JSON error and exit `1` |
| One listing found, acquisition incomplete | `200` with `issues` | Snapshot JSON and exit `1` |
| Snapshot complete | `200` with empty `issues` | Snapshot JSON and exit `0` |

When verification fails or the instrument is unsupported, the response retains the catalog identity and any verification result. It leaves the instrument and closing price null and the financial facts empty. After successful verification, an empty Massive result adds `no_price`, and a typed provider failure adds its own market issue. SEC Company Facts request failures add `company_facts_unavailable`. Missing or conflicting values are withheld, and a disagreement on the fiscal period across selected metrics clears the normalized facts.

### Technical decisions and trade-offs

| Current choice | Rationale and limitations |
| --- | --- |
| Resolve through the SEC catalog, preferring exact ticker, then normalized exact name, then whole-word match. | The catalog relates each symbol to an issuer CIK. Returning candidate listings lets the caller select the share class when a name is ambiguous. A process-local cache avoids repeated catalog requests. It refreshes on demand after 24 hours, or after a 60-second cooldown following a failure. A failed refresh allows matches from the last successful copy, while a miss reports catalog unavailability. |
| Confirm eligibility from the latest original `10-K` in SEC recent submissions. Require a common-stock title, matching ticker and exchange, and incorporation in a US state or DC. | The catalog alone does not establish security type or domicile. Exchange matching recognizes spelling variants of the Nasdaq Stock Market and its US listing tiers. Other venues such as Nasdaq BX and Nasdaq Stockholm remain distinct. The cover-page check can leave new or renamed listings, unfamiliar exchange names and missing or ambiguous tags unconfirmed. |
| Fetch raw Company Facts by CIK and normalize separately in Python. Use USD observations for the selected original filing, its reporting end date and a 350–380 day span between start and end. | The accession ties the value to its source and keeps later comparative observations from changing the selected filing's figures. The normalizer merges identical observations and withholds conflicts. It uses standard US-GAAP tags in priority order, so missing tags, custom tags, transition years, amendments and other currencies can leave gaps. |
| Request a Massive daily aggregate with `adjusted=false`. | This preserves the quoted session price without applying later split adjustments. The parser derives the trade date in New York time and accounts for 9 p.m. timestamps on the previous evening from the December 7, 2026 session onward. The result is a single bar. There is no independent exchange calendar or official close verification. |
| Record provider failures as component issues after verifying the instrument. | Callers can still use supported data from the other provider. Consumers must inspect `issues` even after HTTP `200`. Provider requests have timeouts and no general automatic retry. |

These are implementation choices. Broader issuer eligibility, treatment of amendments and restatements, and any official-close or freshness requirement remain open. The CLI and HTTP snapshot each gather on demand, with no stored snapshot or analysis endpoint.

## Target architecture

The [UC1 specification](uc1.md) defines the report. The backend is intended to gather one consistent snapshot per analysis and compute metrics in Python. The existing LangGraph runs Fundamental, Market and Risk in parallel, then Reviewer, then Decision. The target is for those stages to consume shared evidence and produce a sourced report that the application can save and display.

Relevant filings are intended to be retrieved and indexed on demand. The `LLMProvider` interface and the Qdrant configuration are scaffolding for the future adapters and retrieval pipeline. The provider and model selections remain open.
