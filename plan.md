# Investment Assistant – Project Implementation Plan

## Project scope

Deliver [UC1](docs/uc1.md) using the [shared architecture](docs/architecture.md). Checked items represent implemented or documented work at the stated scope. Live verification is tracked separately.

### TEG assessment

**Final presentation on January 23, 2027 · 100 points**

Team review needed against the official brief. The table totals 100. Confirm the date, weights and separate pitch and demo timings. No course rubric is tracked here.

| Criterion | Points | Where to demonstrate it |
| --- | ---: | --- |
| Problem and concept | 10 | Phase 0 and UC1 |
| Basic GenAI techniques | 10 | Phase 4 prompts, model settings and structured responses |
| Advanced GenAI techniques | 20 | Phases 4–7 tool calls, RAG and agent collaboration |
| Evaluation and limitations | 10 | Phase 10 comparative results and failure analysis |
| Code and architecture quality | 20 | Architecture, tests and CI across Phases 1–9 and 10.3 |
| Teamwork | 10 | Task ownership and reviewed pull requests throughout |
| Business pitch | 10 | Phase 10.4, five minutes |
| Live technical demonstration | 10 | Phase 10.4, approximately ten minutes |

---

## Phase 0 – Project Decisions

Establish the project scope, analytical methodology, and technology decisions.

- [x] Explain the target user's problem, the proposed solution and why GenAI adds value to UC1.
- [x] Define UC1 and its acceptance criteria.
- [x] Limit UC1 to supported common stocks of US-incorporated companies.
- [x] Select a modular monolith architecture.
- [x] Select FastAPI and Streamlit.
- [x] Select LangGraph for agent orchestration.
- [x] Select SQLite for application persistence.
- [x] Select Qdrant for vector storage.
- [x] Select SEC EDGAR as the source of company identities, filings, and financial facts.
- [x] Select Massive as the market data provider.
- [x] Define the investment analysis methodology.
- [x] Define the required financial metrics.
- [x] Define investment horizon, risk, attractiveness, and assessment uncertainty criteria.
- [x] Before Phase 4, justify the LLM and provider choice against tool support, output quality, latency and cost.
- [x] Justify the [embedding model and provider](docs/architecture.md#10-k-indexing) for SEC retrieval.

**Definition of Done:** The project scope and investment methodology are documented. Technology choices are established before their corresponding implementation phases.

---

## Phase 1 – Project Setup

Prepare a shared and reproducible development environment.

- [x] Create a Git repository.
- [ ] Verify anonymous read access to the public [GitHub repository](https://github.com/elizuk/IAIG) after checking for secrets.
- [x] Prepare the project directory structure.
- [x] Configure Python and initial dependency management.
- [x] Prepare backend and frontend Dockerfiles.
- [x] Configure Docker Compose.
- [x] Configure Qdrant and persistent storage.
- [x] Prepare environment configuration and `.env.example`.
- [x] Configure pytest.
- [x] Implement the basic FastAPI application.
- [x] Implement health and configuration status endpoints.
- [x] Prepare the SQLite persistence scaffold.
- [x] Prepare the Streamlit frontend scaffold.
- [x] Prepare the LangGraph workflow scaffold.
- [x] Prepare the initial architecture documentation.
- [x] Define coding-agent instructions in `AGENTS.md`.
- [x] Configure shared Ruff checks and GitHub Actions CI for offline backend tests, lint, formatting and Compose validation.
- [x] Verify a successful [GitHub push run](https://github.com/elizuk/IAIG/actions/runs/49119455027).
- [ ] Confirm CI passes on a pull request without provider credentials.
- [x] Verify consistent application logging.
- [x] Pin direct backend and frontend dependencies. Transitive versions remain unlocked.
- [ ] Have another team member verify a clean checkout, documented startup and offline tests on their computer. Record the revision, environment and outcome.

**Definition of Done:** Every team member can start the application and execute its automated tests using documented instructions.

---

## Phase 2 – Basic Data Acquisition

Provide reliable access to real company data without involving an LLM.

- [x] Implement company name and ticker search in the SEC catalog.
- [x] Handle unknown and ambiguous company names.
- [x] Implement SEC catalog caching.
- [x] Separate company identity from instrument identity.
- [x] Retrieve recent 10-K and 10-Q metadata.
- [x] Retrieve the latest original 10-K.
- [x] Verify the instrument type, exchange, and incorporation jurisdiction.
- [x] Retrieve SEC XBRL Company Facts by CIK.
- [x] Retrieve and validate the unadjusted daily close from Massive.
- [x] Validate market data dates and instrument identity.
- [x] Handle provider timeouts, authentication errors, and rate-limit errors.
- [x] Define the basic Evidence model.
- [x] Build a unified CompanySnapshot.
- [x] Preserve available data when individual providers fail.
- [x] Prepare provider response fixtures and acquisition tests.
- [x] Expose the acquisition snapshot through FastAPI.
- [x] Expose the acquisition snapshot through the JSON CLI.
- [x] Implement bounded retries for transient provider errors.

**Definition of Done:** Given a supported company name or ticker, the system returns a structured acquisition snapshot with dated market data, available financial facts, source references, and data issues.

---

## Phase 3 – Financial Data Processing

Build a deterministic financial analysis layer.

### Phase 3.1 – Financial Calculator Foundation

- [x] Define Pydantic models for company identities, instruments, financial facts, and closing prices.
- [x] Normalize annual USD revenue, net income, and operating income.
- [x] Identify missing and conflicting financial facts.
- [x] Link reported financial facts to Evidence.
- [x] Define a model for calculated financial indicators.
- [x] Implement the initial financial calculator.
- [x] Calculate net profit margin.
- [x] Calculate operating profit margin.
- [x] Preserve periods, units, formulas, and input evidence for calculated indicators.
- [x] Handle missing inputs and invalid denominators.
- [x] Write calculation-correctness tests.

**Checkpoint:** Calculate and verify profitability indicators using the existing CompanySnapshot.

### Phase 3.2 – Historical Financial Performance

- [x] Define rules for comparable fiscal periods and historical disclosures.
- [x] Extend annual normalization to the previous two fiscal years where available.
- [x] Calculate year-over-year revenue growth.
- [x] Calculate net income and operating income changes.
- [x] Calculate historical profitability margins.
- [x] Handle losses, negative comparison bases, and non-comparable periods.
- [x] Test historical normalization and calculations.

**Checkpoint:** Produce a comparable financial history covering up to three fiscal years.

### Phase 3.3 – Financial Health

- [x] Define the required balance sheet metrics.
- [x] Extend financial models to support point-in-time facts.
- [x] Normalize assets and liabilities.
- [x] Normalize shareholders' equity.
- [x] Normalize cash and cash equivalents.
- [x] Normalize interest-bearing debt.
- [x] Calculate total debt and net debt where supported.
- [x] Calculate selected leverage and liquidity indicators.
- [x] Test balance sheet normalization and calculations.

**Checkpoint:** Provide reliable indicators of financial health and indebtedness.

### Phase 3.4 – Cash Flow

- [x] Normalize operating cash flow.
- [x] Normalize capital expenditure.
- [x] Calculate free cash flow.
- [x] Calculate free cash flow margin.
- [x] Test cash flow normalization and calculations.

**Checkpoint:** Evaluate whether the company generates cash from its operations.

### Phase 3.5 – Valuation

- [x] Define the required valuation metrics and their limitations.
- [x] Extend financial models to support per-share values.
- [x] Normalize annual diluted EPS.
- [x] Calculate a price-to-earnings ratio using the latest available annual EPS.
- [x] Validate compatibility between the financial data and the selected share class.
- [x] Preserve the price date and financial reporting period.
- [x] Handle unavailable prices, negative earnings, and incompatible inputs.
- [x] Test valuation calculations.

**Optional:** Add market capitalization, price-to-sales, and additional valuation ratios if reliable share-count data is available.

**Checkpoint:** Produce a basic valuation assessment input using the observed share price.

### Phase 3.6 – Analysis Context and Data Quality

- [x] Extend the existing data issue handling into a consistent quality assessment.
- [x] Define data freshness and comparability rules.
- [x] Distinguish missing, conflicting, stale, and unsupported data.
- [x] Define the limitations of individual financial indicators.
- [x] Introduce stable evidence identifiers within an analysis run.
- [x] Combine the snapshot, calculated indicators, and quality information into an AnalysisContext.
- [x] Expose the enriched context through the CLI.
- [x] Test complete and incomplete analysis contexts.

**Definition of Done:** Given a company name or ticker, the system returns a verified set of financial facts, calculated indicators, evidence, and data quality information without using an LLM.

---

## Phase 4 – Single-Agent Prototype

Build the first analytical workflow using real financial data.

### Phase 4.1 – LLM Integration

- [x] Implement the existing LLM provider interface.
- [x] Version prompt templates in the repository and track the prompt revision used by each run.
- [x] Configure and explain model parameters, including output limits and temperature where supported.
- [x] Validate structured model outputs against Pydantic schemas and handle invalid responses.
- [x] Handle model errors and timeouts.
- [x] Log model settings, prompt revisions, latency, available token usage and financial tool events without secrets.
- [ ] Trace full agent and retrieval steps as introduced, preferably with LangSmith.
- [x] Test the provider using mocked responses.

### Phase 4.2 – Fundamental Agent

- [x] Extend the existing AnalysisRequest and agent finding models.
- [x] Define structured claims with evidence references.
- [x] Implement the Fundamental agent.
- [x] Provide access to financial facts and calculated indicators.
- [x] Provide access to data quality information.
- [x] Verify tool selection and result handling with mocked Responses API turns.
- [x] Validate financial tool arguments before execution and observe live selection and execution (22 calls in Experiment 2).
- [ ] Demonstrate use of a specific returned indicator in a live answer. Saved tool traces record name and status without the metric argument or result.
- [x] Introduce tool-call and execution limits.
- [x] Validate structured agent results.
- [x] Resolve selected financial results and derive their citations in [Python](docs/architecture.md#fundamental-prototype).
- [x] Expose the analysis through the CLI and test with fixed responses.
- [x] Verify alias resolution against the supplied snapshots in both live Fundamental variants.
- [x] Test the agent using complete and incomplete data.

### Phase 4.3 – Baseline

- [x] Preserve a plain LLM analysis mode.
- [x] Preserve the single-agent mode without RAG.
- [x] Define the [evaluation record](docs/evaluation.md#shared-output-format).
- [x] Prepare initial reference evaluation cases.

**Definition of Done:** Given a ticker, the system produces a structured fundamental analysis based on real financial data, calculated indicators, and evidence.

---

## Phase 5 – Dynamic RAG

The Fundamental agent and original 10-K RAG implementation are frozen for multi-agent development. MVP implementation and initial comparison are complete. Further validation remains open.

### Phase 5.1 – Document Processing

- [x] Define [document selection rules and limitations](docs/architecture.md#10-k-document-processing).
- [x] Implement parsing of SEC filing HTML.
- [x] Extract Items 1, 1A and 7 of the selected 10-K.
- [x] Filter hidden markup, contents entries, common page headers and adjacent duplicates.
- [x] Implement section-aware document chunking.
- [x] Preserve filing sections and source locations.
- [x] Define document and chunk metadata.
- [x] Test document parsing and chunking.

### Phase 5.2 – Embeddings and Indexing

- [x] Implement the existing embedding provider interface.
- [x] Configure the Qdrant collection.
- [x] Implement the document ingestion pipeline.
- [x] Generate embeddings and store document chunks with fixed provider responses.
- [x] Use deterministic document and chunk identifiers.
- [x] Prevent repeated indexing of unchanged documents.
- [x] Handle embedding and indexing failures.
- [x] Test ingestion and indexing.
- [x] Verify live OpenAI embedding generation, Qdrant storage and index reuse in the [AAPL experiment](docs/evaluation.md#preliminary-aapl-retrieval-experiment).

### Phase 5.3 – Retrieval

- [x] Implement [dense vector search](docs/architecture.md#10-k-retrieval) over a published 10-K.
- [x] Filter retrieval by CIK, filing date, and document type.
- [x] Prevent retrieval from unrelated companies, filings and inactive versions.
- [x] Return similarity-ranked fragments with source metadata.
- [x] Link retrieved fragments to Evidence and test attribution with fixed vectors.
- [x] Implement `search_company_documents` and verify `--fundamental-rag` with mocked model turns and local Qdrant.
- [x] Demonstrate live retrieval and manually check four cited claims in the [pre-refactor AAPL run](docs/evaluation.md#preliminary-aapl-agent-run).
- [x] Repeat the [paired AAPL trial](docs/evaluation.md#second-aapl-reliability-check) after the financial reference refactor and review the accepted values and cited passages.
- [x] Observe fiscal labels and deterministic fallbacks live. Confirm annual P/E coverage where applicable in both variants.
- [x] Confirm a required search in all 12 eligible RAG runs and complete the initial [AI-assisted passage and citation review](docs/evaluation.md#retrieval-and-documentary-support).
- [ ] Test abstention on unsupported questions across companies.
- [ ] Test live resistance to document-based prompt injection. Offline checks cover backend permissions and citation scope.

**MVP scope.** The agent chooses the question, searches the eligible 10-K and cites retrieved passages. Independent assessment of relevance and interpretation remains in Phase 10.

---

## Phase 6 – Multi-Agent Analysis

Complete at the [accepted analytical MVP scope](docs/evaluation.md#integrated-analytical-workflow). Fundamental v9 without RAG, Market v3 and Risk v2 with eligible 10-K retrieval share one snapshot. Reviewer and Decision remain placeholders.

### Phase 6.1 – Additional Market Data

Supply dated, sourced price history for the shared snapshot.

- [x] Verify Massive daily history access for AAPL (2025-11-27 through 2026-12-31, 274 adjusted bars with volume).
- [x] Retrieve historical daily market prices with series-level Evidence and mocked acquisition tests.
- [x] Use consistently adjusted prices for historical return calculations.
- [x] Calculate selected market performance indicators.
- [x] Calculate basic historical volatility.
- [x] Retrieve trading volume if available.
- [x] Extend the shared AnalysisContext with optional market indicators.
- [x] Test market indicator calculations offline.
- [x] Test market indicator snapshot integration and CLI opt-in offline.
- [x] Verify all six historical indicators against captured live inputs for [four companies](docs/evaluation.md#standalone-market-agent).

**Definition of Done:** All six indicators pass offline checks and match captured live inputs.

### Phase 6.2 – Market Agent

Interpret market performance, historical downside and available valuation context.

- [x] Verify market indicator references and mixed financial and market claims offline.
- [x] Define the Market agent's responsibilities.
- [x] Provide access to historical market indicators and valuation data.
- [x] Implement standalone structured market analysis.
- [x] Require metric references for material market and valuation claims.
- [x] Test the standalone Market agent with fixed responses.
- [x] Expose Market analysis through `--market` and test structural coverage of supported areas.
- [x] Complete the [paired live comparison](docs/evaluation.md#standalone-market-agent) and exploratory review. Select v3 for the standalone MVP after the offline label correction.

**Definition of Done:** Market v3 produces sourced findings and flags missing coverage in the recorded tests.

### Phase 6.3 – Risk Agent

Assess company-specific exposures with bounded metric and filing access.

- [x] Define financial, business, market, and external risk categories.
- [x] Provide bounded financial and market indicators and on-demand 10-K search.
- [x] Implement [standalone Risk analysis](docs/architecture.md#standalone-risk-agent) with ordered exposures, individual assessments and conditional scenarios.
- [x] Check evidence for each statement and separate missing information from identified risks.
- [x] Test `--risk`, retrieval budgets, verification and abstention offline.
- [x] Complete the [controlled live evaluation and independent review](docs/evaluation.md#standalone-risk-agent). Accept Risk v2 as the standalone MVP baseline and close Phase 6.3.

**Definition of Done:** Risk v2 passes the offline checks and has recorded human acceptance.

### Phase 6.4 – Workflow Integration

Run the accepted branches concurrently and preserve each outcome for review.

- [x] Prepare the initial LangGraph workflow.
- [x] Prepare Fundamental, Market, and Risk agent scaffolds.
- [x] Prepare parallel analysis branches in LangGraph.
- [x] Extend [shared workflow state](docs/architecture.md#shared-analysis-workflow) with typed inputs and findings.
- [x] Acquire one AnalysisContext with market history and the optional filing per run. Share the context across all three analytical branches.
- [x] Define per-agent tool access for the integrated baseline.
- [x] Verify parallel Fundamental, Market and Risk execution through LangGraph [offline with fixed model responses](backend/tests/test_workflow_integration.py).
- [x] Join separate typed findings for Reviewer once, preserving claims, evidence and limitations offline. Cross-agent validation belongs to Phase 7.1.
- [x] Run the [live integrated baseline](docs/evaluation.md#integrated-analytical-workflow) once each for AAPL, MSFT, NVDA and GOOGL and record findings and measurements.
- [x] Accept the integrated baseline after [human review of NVDA and GOOGL](docs/evaluation.md#integrated-analytical-workflow).
- [x] Isolate expected analytical failures and preserve partial findings.
- [x] Bound execution using the fixed graph, LangGraph step limit and existing agent budgets.
- [x] Record separate per-agent execution metadata.
- [x] Verify parallel failures, the all-failed outcome and execution limits offline. Phase 6.4 is complete.

**Definition of Done:** Three specialized agents analyze the same company using a consistent data snapshot, their assigned tools, and verifiable evidence.

### Optional extensions deferred from Phase 6

These items remain unimplemented and do not block the analytical MVP. For each selected extension, verify coverage, dated evidence and handling of missing inputs before enabling it.

- [ ] Verify remaining Massive endpoint access and subscription limits.
- [ ] Retrieve recent 8-K metadata.
- [ ] Retrieve relevant recent 8-K documents on demand.
- [ ] Determine whether an additional news provider is necessary.
- [ ] Integrate an external company news provider only if justified.
- [ ] Provide access to recent company disclosures and available news.
- [ ] Link remaining market data and documents to Evidence.
- [ ] Extend valuation context if integrated evaluation identifies a material gap.

---

## Phase 7 – Review and Decision

Deliver the [UC1 report](docs/uc1.md#target-report) through the existing graph. Phases 7.1–7.4 form the required annual-data path. Use NVDA and GOOGL for development evaluations. Phase 7.5 is a high-priority improvement before comprehensive evaluation. Keep the accepted annual workflow available throughout.

### Phase 7.1 – Deterministic Evidence Validation

Establish which structured claims can be checked against the shared snapshot before semantic review.

- [ ] 7.1.1 Audit the [shared verifier](docs/architecture.md#data-contracts), metric lookup, retrieval records and agent checks. Identify reusable checks and uncovered cases.
- [ ] 7.1.2 Resolve references across the three findings within one run. Consolidate shared sources while retaining each claim's agent, metric inputs and filing passage locator.
- [ ] 7.1.3 Check evidence ID, issuer, listing, filing, section and retrieved passage identity. Match numerical facts to original Python results, periods, units, price dates and values. Flag missing, ambiguous and unsupported references.
- [ ] 7.1.4 Group equivalent facts once. Report conflicting values only on comparable bases. Test different fiscal periods, units, share classes and adjustment bases separately.
- [ ] 7.1.5 Return typed issues with claim references and reasons. Regression-test valid, duplicate, altered, foreign and unavailable facts and the [invalid scenario citations](docs/evaluation.md#integrated-analytical-workflow). Retain quantity warnings for Reviewer without adding prose heuristics.

**Definition of Done:** Fixed fixtures reproduce expected issues without a model call. Every accepted fact resolves to the original result and unsupported claims remain identifiable.

### Phase 7.2 – Reviewer Agent

Assess whether each finding is suitable for synthesis using Phase 7.1 results and source material.

- [x] Prepare the Reviewer agent scaffold.
- [ ] 7.2.1 Define typed review inputs and outputs covering claim disposition, supporting references, contradictions, omissions, uncertainty and suitability for Decision.
- [ ] 7.2.2 Build bounded context from findings, limitations, validation results and relevant source passages. Preserve filing, section and date. Treat text as untrusted and flag missing or truncated evidence.
- [ ] 7.2.3 Implement a versioned prompt and structured model call. Assess semantic consistency, citation relevance, unsupported causality, materiality, reporting freshness, material omissions and conflicting interpretations.
- [ ] 7.2.4 Validate review structure and references against supplied claims and evidence. Prevent a review from overriding deterministic failures. Test malformed output and unknown IDs.
- [ ] 7.2.5 Evaluate clean and deliberately corrupted pairs offline using the [Reviewer experiment](#phase-102--comparative-evaluation). Test scoring with fixed responses and score captured reviews separately. Include [wrong trend directions](docs/evaluation.md#where-reasoning-failed), missing periods in MSFT's growth claim, quantity warnings, weak materiality arguments and [topic-only Risk citations](docs/evaluation.md#standalone-risk-agent). Distinguish incomplete retrieval from absence of risk. Accept “slight decline” and “essentially flat” for GOOGL's 32.11% to 32.03% margin change while flagging a claim that the margin rose.
- [ ] 7.2.6 Run controlled detection trials on frozen pairs and evaluate live NVDA and GOOGL findings. Inspect misses and false alarms separately from reference errors.
- [ ] 7.2.7 Refine only where observed errors justify a change. Replay the same cases and record human acceptance or remaining blockers.

**Definition of Done:** A human reviewer accepts the structured assessments on both development cases after inspecting detection results, missed errors and false positives.

### Phase 7.3 – Decision Agent

Synthesize the reviewed evidence into a qualified investment assessment at the observed price.

- [x] Prepare the Decision agent scaffold.
- [ ] 7.3.1 Adopt the [UC1 categories and thresholds](docs/uc1.md#qualitative-assessment) unchanged for attractiveness, risk, confidence and horizon. Separate investment risk from assessment uncertainty. Exclude unsupported numerical scores, target prices and return probabilities.
- [ ] 7.3.2 Define `InvestmentReport` and typed supporting claims, references, limitations and abstentions. Distinguish facts, interpretations and scenarios.
- [ ] 7.3.3 Build bounded context from reviewed findings, eligible evidence and unresolved issues. Preserve counterarguments, market dates and reporting periods.
- [ ] 7.3.4 Implement an initial versioned prompt and structured call. Require a supported thesis, justified horizon, risk and attractiveness, arguments for and against, material risks, monitoring and invalidation conditions, and confidence with reasons.
- [ ] 7.3.5 Validate report structure, categories, constraints and material citations with Phase 7.1 checks. Test references to rejected claims and invented figures.
- [ ] 7.3.6 Test incomplete, conflicting, stale and unavailable evidence. Preserve supported sections, withhold unsupported conclusions and mark valuation unavailable without a reliable price. Exercise `INSUFFICIENT_DATA`, `UNKNOWN` and an undetermined horizon.
- [ ] 7.3.7 Evaluate NVDA and GOOGL using accepted reviews. Obtain human assessment of the thesis, counterarguments, uncertainty and abstentions.

**Definition of Done:** Both development reports pass structural checks and human review. Missing-price and conflicting-evidence fixtures demonstrate appropriate abstention.

### Phase 7.4 – Integrated Analytical Workflow

Establish an accepted annual-data baseline before changing financial coverage.

- [ ] 7.4.1 Connect the three parallel agents, evidence checks, Reviewer and Decision in the [existing graph](docs/architecture.md#shared-analysis-workflow). Verify one acquisition, one join and ordered synthesis.
- [ ] 7.4.2 Update graph limits, context and model budgets and per-agent measurements for all five agents. Test the bounds and preserve isolation of calls, usage and errors.
- [ ] 7.4.3 Handle Reviewer and Decision failures explicitly. Keep original findings and evidence inspectable. Prevent unreviewed conclusions or a failed synthesis from appearing as a completed report.
- [ ] 7.4.4 Expose the complete report through the CLI with source links, dates, gaps and run status.
- [ ] 7.4.5 Test the full CLI workflow offline with fixed providers, including partial branches, unavailable evidence, invalid references and failed review or synthesis.
- [ ] 7.4.6 Run NVDA and GOOGL live. Save a trace from acquisition through the final report with frozen snapshots, filing versions, prompts, model settings and usage.
- [ ] 7.4.7 Have the team review quality, evidence, redundancy, elapsed time and dated cost estimates. Record acceptance and freeze the annual baseline.

**Definition of Done:** Both annual CLI reports and their five-agent traces are accepted and reproducible from saved inputs and responses. Failure cases retain supported outputs without misleading conclusions.

### Phase 7.5 – Financial Data Freshness

**High priority after 7.4.** Preserve annual history. Start with the latest comparable quarter and prior-year counterpart for revenue, operating income, net income and margins. Add longer histories only as needed for supported trailing twelve months (TTM) metrics.

- [ ] 7.5.1 Audit SEC quarterly facts, fiscal calendars, amendments and filing availability dates. Define the information available at each analysis cutoff to prevent look-ahead bias.
- [ ] 7.5.2 Acquire and normalize recent 10-Q statements. Separate standalone quarters from cumulative year-to-date flows. Derive fourth quarters only from compatible annual and nine-month figures with cited inputs.
- [ ] 7.5.3 Calculate quarterly year-over-year changes and margins in Python. Test non-calendar years, unequal periods, revisions and gaps. Withhold non-comparable results.
- [ ] 7.5.4 Calculate TTM results from four compatible quarters. Recompute margins from totals. Allow valuation only with reliable dated prices, compatible share classes, EPS and split bases.
- [ ] 7.5.5 Extend `AnalysisContext` and evidence with explicit annual, quarterly and TTM periods, filing dates, freshness and availability. Regression-test unchanged annual results.
- [ ] 7.5.6 Retrieve relevant recent 10-Q passages alongside 10-K evidence. Verify form, version, section and cutoff for each citation.
- [ ] 7.5.7 Adapt analytical inputs, prompts and validators only where period distinctions require changes. Test stale, mixed-period and annual-only cases.
- [ ] 7.5.8 Run the [controlled freshness comparison](#phase-102--comparative-evaluation) and record the human decision on which coverage to use for final evaluation.

**Definition of Done:** Comparable quarterly facts and supported TTM results trace to filings available at the cutoff. The comparison documents gains, errors and gaps. Broader quarterly balance-sheet, cash-flow and valuation coverage is optional.

---

## Phase 8 – Persistence and API

Expose the accepted Phase 7.4 workflow through FastAPI and preserve original results in SQLite using SQLAlchemy. Support the coverage selected for release without requiring quarterly data for older runs.

### Phase 8.1 – Analysis lifecycle and persistence contracts

Define how one request becomes an inspectable historical run.

- [x] Configure SQLite and SQLAlchemy.
- [x] Prepare the initial analysis history model.
- [ ] Define run identity, timestamps, allowed status transitions and report availability. Separate execution failure from analytical completeness.
- [ ] Extend the existing schema and test initialization with both new and existing history.

**Definition of Done:** Lifecycle tests cover successful, partial, unavailable and failed outcomes without losing existing records.

### Phase 8.2 – Storage of analysis records

Preserve the evidence behind each decision.

- [ ] Implement repository operations for run status, original snapshot, indicators and evidence including cited passages and locators.
- [ ] Store agent findings, validation and review results, report, prompt and model versions and execution metadata. Exclude credentials and raw sensitive payloads.

**Definition of Done:** A saved run round-trips with original values, citations and limitations even after the current snapshot or index changes.

### Phase 8.3 – Analysis submission and status tracking

Let a client start and follow one UC1 analysis.

- [ ] Accept one company name or ticker, apply existing lookup rules and return a run identifier or clear lookup outcome.
- [ ] Connect execution to persisted status updates and expose status by run ID, including available results and safe errors.

**Definition of Done:** A client follows one submission to a terminal state without starting another analysis.

### Phase 8.4 – Report retrieval, history and JSON export

Make saved results independently accessible.

- [ ] List history with company, dates, status and report availability. Retrieve the selected report with its original supporting evidence.
- [ ] Export the saved report and references as JSON. Test unknown runs and unavailable reports.

**Definition of Done:** History, detail and export agree for the same run with providers disconnected.

### Phase 8.5 – Failures, incomplete runs and restarts

Keep recorded status trustworthy across interruptions.

- [ ] Define what remains inspectable after acquisition, model, validation or storage failures. Test interrupted writes and incomplete reports.
- [ ] Define and test how startup handles unfinished runs without silent paid reruns or duplicate reports.

**Definition of Done:** A restart retains completed history and leaves interrupted runs identifiable with an honest status.

### Phase 8.6 – API and persistence integration tests

Verify the full FastAPI and SQLite lifecycle with fixed providers.

- [ ] Exercise submission, status, retrieval, history and export for successful and degraded runs.
- [ ] Reopen the database after restart. Check evidence identity, separation of repeated runs and zero provider calls during historical reads.

**Definition of Done:** Automated integration tests reproduce the lifecycle and failure contracts through HTTP.

---

## Phase 9 – Frontend

Build the single-input Streamlit experience over the Phase 8 HTTP API. Keep provider access, calculations and analysis in FastAPI.

### Phase 9.1 – User flow and report information architecture

Design the path from assessment to original evidence.

- [x] Prepare the frontend application.
- [x] Establish communication with FastAPI.
- [ ] Map entry, lookup, progress, report and history views using complete and partial examples.
- [ ] Place supporting arguments, findings, review, sources and technical details behind progressively deeper inspection.

**Definition of Done:** A walkthrough reaches a cited source from a conclusion without requiring technical detail on the main screen.

### Phase 9.2 – Company lookup and submission

Start analysis from a single name or ticker.

- [ ] Add the analysis form and display the resolved company, listing and instrument.
- [ ] Handle unknown, ambiguous and unsupported inputs. Show candidates and let the user refine the same field.

**Definition of Done:** Equivalent name and ticker cases identify the same listing. Invalid cases explain how to proceed.

### Phase 9.3 – Progress and execution status

Show what the backend has actually completed.

- [ ] Track the run ID across Streamlit reruns and show available progress, partial results and safe errors.
- [ ] Test refresh, interrupted connections and terminal states without resubmitting the request.

**Definition of Done:** The displayed status matches the API and refresh never creates a duplicate run.

### Phase 9.4 – Main investment report

Present the [UC1 assessment](docs/uc1.md#target-report) and its limits first.

- [ ] Show the thesis, horizon, attractiveness, risk, confidence and dated price. Explain missing evidence and withheld conclusions next to affected sections.
- [ ] Link arguments and counterarguments to material risks, monitoring conditions and thesis invalidation.

**Definition of Done:** A reader can distinguish risk from uncertainty and identify what evidence limits the assessment.

### Phase 9.5 – Financial metrics and visualizations

Show trends with comparable periods and units.

- [ ] Present sourced figures and calculated indicators with dates, units and availability.
- [ ] Chart useful comparisons such as margin trends and returns across labeled windows. Keep annual, quarterly and TTM bases distinct when present.

**Definition of Done:** Values match the API and missing periods never appear as zero or as comparable observations.

### Phase 9.6 – Findings, review and evidence inspection

Make each material claim traceable.

- [ ] Connect claims to agent findings, Reviewer judgments, validation issues, cited passages and clickable original sources.
- [ ] Offer recorded status, tool usage, timings and token counts on demand. Exclude hidden model reasoning.

**Definition of Done:** A user can inspect a figure's inputs and a document claim's filing and section, including any review warning.

### Phase 9.7 – History and JSON export

Revisit a saved assessment without new analysis.

- [ ] Display history and reopen the selected report with its original dates and evidence.
- [ ] Offer the Phase 8 JSON export and show unavailable or incomplete runs clearly.

**Definition of Done:** Reopened and exported reports match the selected run without provider calls.

### Phase 9.8 – End-to-end testing and usability refinement

Verify the [UC1 acceptance criteria](docs/uc1.md#target-acceptance-criteria) in the running application.

- [ ] Automate Streamlit through FastAPI with fixed providers. Submit a name or ticker, inspect report and sources, reopen history and export JSON.
- [ ] Test ambiguity, missing price and partial failure. Observe a user walkthrough, resolve usability blockers and repeat affected checks.

**Definition of Done:** The complete and degraded flows pass without code access and the walkthrough records outstanding limitations.

---

## Phase 10 – Evaluation and Delivery

Evaluate the analytical quality and prepare the project for delivery.

### Phase 10.1 – Reference Dataset and Human Evaluation Methodology

Prepare independent references and agree how to judge the [UC1 criteria](docs/uc1.md#evaluation) before final trials.

- [x] Define automated coverage and consistency checks and an exploratory six-criterion rubric.
- [ ] Agree on human scoring criteria, acceptance thresholds and a procedure for resolving disagreements. Pilot the rubric on development cases.
- [ ] Expand beyond the NVDA and GOOGL development cases before final acceptance with representative companies from different industries.
- [ ] Include profitable and unprofitable companies.
- [x] Include incomplete data cases for debt, cash flow and share-class valuation.
- [ ] Prepare verified reference financial facts and calculations. Check Python results against external figures beyond the preliminary Apple checks.
- [ ] Before final evaluation, revisit [financial gaps](docs/evaluation.md#filing-checks-after-experiment-1) against original SEC facts and filings. Check alternative XBRL representations for missing `ShortTermBorrowings` across AAPL, MSFT, NVDA and GOOGL, qualifying NVDA capex for FCF and its margin, and class-specific GOOGL EPS for annual P/E. Avoid overlapping debt and unsupported share-class assumptions. Keep unjustified values unavailable. Regression-test corrections and repeat the four-company preflight.
- [ ] Prepare reference document passages and evidence.
- [ ] Freeze input snapshots and document versions for reproducible comparisons.

**Definition of Done:** The expanded cases have frozen inputs, independently checked figures and passages, known gaps and an agreed human scoring procedure.

### Phase 10.2 – Comparative Evaluation

Measure the contribution and limits of each approach using the [comparison method](docs/evaluation.md#comparison-method). Preserve earlier results as historical evidence.

- [x] Implement the [three-variant runner](docs/evaluation.md#running-the-experiment) and verify 36 attempts offline.
- [x] Complete and retain all 36 attempts from [Experiment 1](docs/evaluation.md#experiment-1--initial-comparative-evaluation), including refusals and blocked runs.
- [x] Separate the plain prompts, constrain financial aliases, require the first eligible search and correct shared-symbol debt handling. Verify offline and repeat the four-company data preflight.
- [x] Run one live AAPL trial per variant (`20261231T135021005746Z`) with the revised baseline, aliases and first search.
- [x] Complete [Experiment 2](docs/evaluation.md#experiment-2--revised-comparison) with 36 successful executions. Compare plain, Fundamental and Fundamental + RAG on coverage, failures, latency and token use.
- [x] Record exploratory AI assessments of factual correctness, completeness, justification, risks, transparency and readability.

#### Primary experiments in priority order

Use Phase 10.1 references, a common cutoff and a documented repetition policy. Freeze applicable snapshots, document versions and provider settings. Record exceptions, retrieval and index reuse, revision, prompts, model IDs and parameters. Retain failures, structured results, sanitized traces, CSV measurements and human judgments using the [existing format](docs/evaluation.md#shared-output-format). Report latency, tokens and cost at dated prices. Reuse Phase 7 development trials where inputs match and distinguish them from expanded final evaluation.

- [ ] **1. Four variants.** What does each approach deliver for UC1? Compare plain LLM, Fundamental, Fundamental + RAG and the full five-agent workflow with RAG on the same companies and model. Keep plain ticker-only and share frozen inputs among eligible variants. Human judges check common claims for factual and calculation accuracy, attribution, unsupported assertions and risk coverage. Report task-specific completeness, decision quality, abstention and failure rates separately. Publish paired case tables and examples. Different roles and data access limit causal attribution.
- [ ] **2. Reviewer detection.** Which errors escape review? Pair unchanged findings with human-labeled copies containing one introduced error at a time. Hold underlying evidence and Reviewer settings fixed. Separate deterministic rejections from semantic detections. Preserve an answer key and report detected errors, misses, recall by error type and false positives on valid controls. Humans adjudicate disputed flags. Use recorded or fixed responses for offline tests and identify live model trials separately.
- [ ] **3. Freshness.** Does newer evidence change or improve conclusions? Compare the frozen 7.4 annual baseline with 7.5 enrichment at the same market date and filing cutoff. Match model settings, annual inputs and prompts where possible. Record necessary prompt differences. Publish paired report changes, reporting lag, period errors, evidence coverage and cost. Humans judge whether changed conclusions are justified.
- [ ] **4. Complete reports.** Can a reader rely on the reasoning and locate its support? Have independent judges score complete and evidence-limited workflow reports against the same case references and UC1 rubric. Hold the workflow version fixed. Retain score sheets, disagreements and adjudicated examples covering thesis balance, risk, horizon, confidence, citation relevance, material omissions and appropriate abstention.
- [ ] **5. Model choice after stabilization.** Where does GPT-6.2 Sol improve on the GPT-6 Luna development default? Change one agent's model at a time where practical across all five roles. Match frozen inputs, prompts and comparable execution settings. Record per-role accuracy, evidence alignment, unsupported claims, reasoning quality, latency, usage and incremental cost. Require human usefulness judgments and a documented rationale before adopting a costlier model.

- [ ] Summarize failure patterns and limitations across experiments. Investigate rejected Market summaries, Risk retrieval diversity and material exposure coverage. Investigate Risk latency if it becomes problematic.
- [ ] Test short document references (`d01`, `d02`) resolved deterministically to evidence IDs. Compare invalid citations and evidence preservation.

**Definition of Done:** Each primary question has a reproducible comparison, human findings and explicit limits. Differences in scope, data access or execution conditions are disclosed.

#### Optional experiments outside the acceptance criteria

- [ ] Compare one bounded correction round with the accepted single review pass. Check corrected and newly introduced errors, time and cost.
- [ ] Assess simultaneous ingestion of the same filing before enabling both RAG branches. On frozen inputs compare A (Fundamental without RAG) and B (Fundamental with RAG). In both runs Market uses no retrieval and Risk uses RAG. Measure incremental information, redundancy, evidence coverage, usefulness to Reviewer and Decision, token usage and latency.
- [ ] Compare `text-embedding-3-small` with a more capable embedding model using identical frozen documents, chunking, queries and retrieval limits in separate compatible indexes. Measure relevance, ranking, evidence coverage, diversity, [repeated passages across searches](docs/evaluation.md#standalone-risk-agent), downstream analytical usefulness, embedding cost, indexing time, storage and query latency. Separately test whether deduplication or candidate selection improves analysis within the same context budget.
- [ ] Compare prompt revisions for Fundamental, Market, Risk, Reviewer or Decision on frozen inputs with fixed model and provider settings. Check facts, evidence alignment, reasoning, usefulness and repetition. Measure input, output and total tokens, latency, context consumed and value to Reviewer and Decision. Assess full workflow cost and quality where practical.

### Phase 10.3 – Reliability and Security

Verify the release against failure cases across the graph, API, storage and UI.

- [ ] Test invalid and ambiguous company inputs.
- [ ] Test unsupported instruments.
- [ ] Test missing and conflicting financial data.
- [ ] Test API authentication and rate-limit failures.
- [ ] Test provider outages.
- [ ] Test LLM and individual agent failures.
- [ ] Test prompt injection through external documents.
- [ ] Perform a final secret review of tracked files, Git history, CI logs, traces and demo materials before delivery.
- [ ] Verify execution and cost limits.
- [ ] Run offline unit and integration tests and verify the Phase 9 E2E scenario through Docker Compose. Record the final CI result.

**Definition of Done:** The release record links test outcomes, CI, resource checks and secret review. Unresolved failures are identified and assessed before delivery.

### Phase 10.4 – Documentation, Presentation and Delivery

Make the project reproducible and demonstrate the [TEG assessment](#teg-assessment) criteria. Confirm provisional timings and weights against the official brief.

- [ ] Update architecture documentation.
- [x] Document the investment methodology in [UC1](docs/uc1.md#methodology-and-evaluation).
- [ ] Document agent responsibilities and available tools.
- [ ] Document data providers and known limitations.
- [x] Document the original 10-K RAG pipeline.
- [x] Document the first two comparisons and their limitations.
- [ ] Document the final multi-agent evaluation.
- [ ] Prepare startup and configuration instructions.
- [ ] Check coding-agent instructions and configuration against the repository and audit [AGENTS_REPORT.md](AGENTS_REPORT.md) for accurate usage, corrections and verification claims.
- [ ] Rehearse a five-minute business pitch covering the user problem, solution, value and limitations.
- [ ] Rehearse an approximately ten-minute live technical demonstration of UC1, cited evidence, tool calls, RAG, agent traces and evaluation findings.
- [ ] Match each assessment criterion to delivery evidence and confirm formal submission requirements.

**Definition of Done:** A teammate reproduces the documented project and demo. The team records rehearsals, final evaluation evidence and confirmed submission requirements.

---

## Future Extensions – Outside the TEG MVP

- Additional currencies and international markets.
- Sector-specific financial analysis.
- Peer company comparisons.
- Advanced valuation models.
- Company screening.
- Portfolio monitoring and portfolio-level analysis.
- Periodic and event-driven analyses.
- Real-time market data.
- Paper trading.
- Automated trading with explicit authorization and safeguards.
- Migration to PostgreSQL if needed.

---

## Implementation Workflow

For each implementation increment:

1. Assign a team owner to the task and agree on its purpose.
2. Agree on the expected behavior and technical approach.
3. Inspect the existing implementation.
4. Define one bounded task for the coding agent.
5. Define acceptance criteria and required tests.
6. Implement the task.
7. Review the changes, tests, and known limitations.
8. Update documentation and mark only verified checklist items complete.
9. Open a pull request linked to the task. Record another team member's review and resolve feedback before merging.

Do not implement unrelated features or make substantial architectural changes without prior agreement.
