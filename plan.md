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

The integrated analytical MVP is complete through Phase 6.4. The wider Phase 6 checklist remains open for the provider, disclosure and news items in 6.1 and 6.2.

### Phase 6.1 – Additional Market Data

- [x] Verify Massive daily history access for AAPL (2025-11-27 through 2026-12-31, 274 adjusted bars with volume).
- [ ] Verify remaining Massive endpoint access and subscription limits.
- [x] Retrieve historical daily market prices with series-level Evidence and mocked acquisition tests.
- [x] Use consistently adjusted prices for historical return calculations.
- [x] Calculate selected market performance indicators.
- [x] Calculate basic historical volatility.
- [x] Retrieve trading volume if available.
- [ ] Retrieve recent 8-K metadata.
- [ ] Retrieve relevant recent 8-K documents on demand.
- [ ] Determine whether an additional news provider is necessary.
- [ ] Link remaining market data and documents to Evidence.
- [x] Extend the shared AnalysisContext with optional market indicators.
- [x] Test market indicator calculations offline.
- [x] Test market indicator snapshot integration and CLI opt-in offline.
- [x] Verify all six historical indicators against captured live inputs for [four companies](docs/evaluation.md#standalone-market-agent).

**Optional:** Integrate an external company news provider.

### Phase 6.2 – Market Agent

- [x] Verify market indicator references and mixed financial and market claims offline.
- [x] Define the Market agent's responsibilities.
- [x] Provide access to historical market indicators and valuation data.
- [ ] Provide access to recent company disclosures and available news.
- [x] Implement standalone structured market analysis.
- [x] Require metric references for material market and valuation claims.
- [x] Test the standalone Market agent with fixed responses.
- [x] Expose Market analysis through `--market` and test structural coverage of supported areas.
- [x] Complete the [paired live comparison](docs/evaluation.md#standalone-market-agent) and exploratory review. Select v3 for the standalone MVP after the offline label correction.
- [ ] Optional. Extend valuation context if integrated evaluation identifies a material gap.

### Phase 6.3 – Risk Agent

- [x] Define financial, business, market, and external risk categories.
- [x] Provide bounded financial and market indicators and on-demand 10-K search.
- [x] Implement [standalone Risk analysis](docs/architecture.md#standalone-risk-agent) with ordered exposures, individual assessments and conditional scenarios.
- [x] Check evidence for each statement and separate missing information from identified risks.
- [x] Test `--risk`, retrieval budgets, verification and abstention offline.
- [x] Complete the [controlled live evaluation and independent review](docs/evaluation.md#standalone-risk-agent). Accept Risk v2 as the standalone MVP baseline and close Phase 6.3.

### Phase 6.4 – Workflow Integration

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

---

## Phase 7 – Review and Decision

Enable agent collaboration and produce the final investment report.

### Phase 7.1 – Deterministic Evidence Validation

Extend the [shared evidence checks](docs/architecture.md#data-contracts) to the workflow and final report.

- [ ] Validate evidence identifiers.
- [ ] Validate referenced company identities.
- [ ] Validate numerical claims against available facts and calculated indicators.
- [ ] Validate periods and units.
- [ ] Identify missing or invalid references.
- [ ] Flag unsupported claims.
- [ ] Test evidence validation.

### Phase 7.2 – Reviewer Agent

- [x] Prepare the Reviewer agent scaffold.
- [ ] Implement the Reviewer agent.
- [ ] Provide access to analytical findings and referenced evidence.
- [ ] Verify semantic consistency between claims and sources.
- [ ] Detect contradictions between agent findings.
- [ ] Identify unsupported interpretations.
- [ ] Identify material gaps in the analysis.
- [ ] Produce a structured review result.
- [ ] Test [fiscal comparisons](docs/evaluation.md#where-reasoning-failed) for direction and citation coverage of every period. Check unsupported causal links and inspect [quantity warnings](docs/architecture.md#data-contracts) against the evidence.
- [ ] Use [Risk cases](docs/evaluation.md#standalone-risk-agent) to test weak materiality justifications and citations that match only the topic. Distinguish incomplete retrieval from evidence that an exposure is absent.

### Phase 7.3 – Decision Agent

- [x] Prepare the Decision agent scaffold.
- [ ] Define the InvestmentReport model.
- [ ] Implement the Decision agent.
- [ ] Provide access to analytical findings, evidence, and the review result.
- [ ] Assess investment attractiveness.
- [ ] Assess investment risk.
- [ ] Suggest and justify an investment horizon.
- [ ] Identify arguments for and against the investment.
- [ ] Formulate an investment thesis.
- [ ] Identify conditions that could invalidate the thesis.
- [ ] Define conditions worth monitoring.
- [ ] Communicate assessment uncertainty.
- [ ] Handle insufficient evidence.
- [ ] Validate the final report and its references.
- [ ] Expose the complete report through the CLI.
- [ ] Verify a real multi-agent trace from parallel analysis through Reviewer and Decision to the final report.

**Optional:** Introduce one bounded correction round based on reviewer findings.

**Definition of Done:** The system produces a complete investment report based on specialized analyses, verified evidence, and reviewed findings.

---

## Phase 8 – Persistence and API

Transform the analytical workflow into an application with persistent history.

- [x] Configure SQLite and SQLAlchemy.
- [x] Prepare the initial analysis history model.
- [ ] Extend the database schema to support analysis runs.
- [ ] Implement the report repository.
- [ ] Save analysis execution statuses.
- [ ] Save input snapshots and calculated indicators.
- [ ] Save individual agent findings.
- [ ] Save evidence and final reports.
- [ ] Save model versions and execution metadata.
- [ ] Implement the analysis-start endpoint.
- [ ] Implement the analysis-status endpoint.
- [ ] Implement the report retrieval endpoint.
- [ ] Implement JSON report export.
- [ ] Implement the analysis history endpoint.
- [ ] Handle execution errors and incomplete reports.
- [ ] Test persistence and API behavior.

**Definition of Done:** The analytical workflow is available through a REST API. Completed analyses can be retrieved together with their original data and evidence.

---

## Phase 9 – Frontend

Complete the minimal Streamlit user interface.

- [x] Prepare the frontend application.
- [x] Establish communication with FastAPI.
- [ ] Add a new-analysis form.
- [ ] Add company name or ticker entry.
- [ ] Handle unknown and ambiguous company names.
- [ ] Display the resolved company and instrument.
- [ ] Display analysis execution status.
- [ ] Present the financial data and calculated indicators.
- [ ] Present individual agent findings.
- [ ] Present the investment report.
- [ ] Display evidence and clickable source links.
- [ ] Clearly display missing data and uncertainties.
- [ ] Display analysis history.
- [ ] Allow users to open previous reports.
- [ ] Allow JSON report export.
- [ ] Automate the complete UC1 E2E test through Streamlit and FastAPI with fixed provider responses. Submit a name or ticker, inspect the report and sources, then reopen the saved report.

**Definition of Done:** The user can perform an investment analysis, inspect its sources, and revisit historical reports without interacting with the code.

---

## Phase 10 – Evaluation and Hardening

Evaluate the analytical quality and prepare the project for delivery.

### Phase 10.1 – Evaluation Dataset

- [x] Define automated coverage and consistency checks and an exploratory six-criterion rubric.
- [ ] Agree on independent human scoring criteria for the complete UC1 report.
- [ ] Expand beyond the NVDA and GOOGL development cases before final acceptance with representative companies from different industries.
- [ ] Include profitable and unprofitable companies.
- [x] Include incomplete data cases for debt, cash flow and share-class valuation.
- [ ] Prepare verified reference financial facts and calculations.
- [ ] Before final evaluation, revisit [financial gaps](docs/evaluation.md#filing-checks-after-experiment-1) against original SEC facts and filings. Check alternative XBRL representations for missing `ShortTermBorrowings` across AAPL, MSFT, NVDA and GOOGL, qualifying NVDA capex for FCF and its margin, and class-specific GOOGL EPS for annual P/E. Avoid overlapping debt and unsupported share-class assumptions. Keep unjustified values unavailable. Regression-test corrections and repeat the four-company preflight.
- [ ] Prepare reference document passages and evidence.
- [ ] Freeze input snapshots and document versions for reproducible comparisons.

**High priority before comprehensive evaluation**

- [ ] Assess extending annual history with the latest quarterly statements, recent 10-Q facts and retrieval alongside 10-K evidence. Separate annual, quarterly and trailing twelve months (TTM) metrics. Include quarterly year-over-year comparisons and supported TTM valuation. Track reporting freshness and filing availability as of the analysis date to avoid look-ahead bias. Account for fiscal calendars, cumulative year-to-date reporting, derived fourth quarters, amendments and comparable periods.

### Phase 10.2 – Comparative Evaluation

- [x] Implement the [three-variant runner](docs/evaluation.md#running-the-experiment) and verify 36 attempts offline.
- [x] Complete and retain all 36 attempts from [Experiment 1](docs/evaluation.md#experiment-1--initial-comparative-evaluation), including refusals and blocked runs.
- [x] Separate the plain prompts, constrain financial aliases, require the first eligible search and correct shared-symbol debt handling. Verify offline and repeat the four-company data preflight.
- [x] Run one live AAPL trial per variant (`20261231T135021005746Z`) with the revised baseline, aliases and first search.
- [x] Complete [Experiment 2](docs/evaluation.md#experiment-2--revised-comparison) with 36 successful executions. Compare plain, Fundamental and Fundamental + RAG on coverage, failures, latency and token use.
- [x] Record exploratory AI assessments of factual correctness, completeness, justification, risks, transparency and readability.
- [ ] Independently evaluate semantic quality, unsupported claims, citation support and abstention with human judges.
- [ ] Check calculation correctness against external reference figures beyond the preliminary Apple checks.
- [ ] Compare monetary costs with dated prices.
- [ ] Keep GPT-6 Luna as the development default. Once analytical behavior stabilizes, compare GPT-6.2 Sol separately for Fundamental, Market, Risk, Reviewer and Decision where practical. Match frozen inputs, prompt revisions and comparable execution settings. Assess factual correctness, evidence alignment, reasoning, unsupported claims, usefulness, latency, tokens and API cost estimated from measured usage and dated rates. Adopt a costlier model only where observed gains justify it.
- [ ] Evaluate the complete multi-agent workflow with RAG. Compare all four variants on frozen cases, linking results to traces, prompt revisions, model versions and parameters.
- [ ] Optional. Assess simultaneous ingestion of the same filing before enabling both RAG branches. On frozen inputs compare A (Fundamental without RAG) and B (Fundamental with RAG). In both runs Market uses no retrieval and Risk uses RAG. Measure incremental information, redundancy, evidence coverage, usefulness to Reviewer and Decision, token usage and latency.
- [ ] Identify remaining limitations and failure patterns in the complete workflow. Investigate rejected Market summaries and test short document references (`d01`, `d02`) resolved deterministically to evidence IDs. Evaluate Risk retrieval diversity and material exposure coverage. Investigate latency if Risk becomes a bottleneck.
- [ ] Optional. Compare `text-embedding-3-small` with a more capable embedding model using identical frozen documents, chunking, queries and retrieval limits in separate compatible indexes. Measure relevance, ranking, evidence coverage, diversity, [repeated passages across searches](docs/evaluation.md#standalone-risk-agent), downstream analytical usefulness, embedding cost, indexing time, storage and query latency. Separately test whether deduplication or candidate selection improves analysis within the same context budget.
- [ ] Optional. Compare prompt revisions for Fundamental, Market, Risk, Reviewer or Decision on frozen inputs with fixed model and provider settings. Check facts, evidence alignment, reasoning, usefulness and repetition. Measure input, output and total tokens, latency, context consumed and value to Reviewer and Decision. Assess full workflow cost and quality where practical.

### Phase 10.3 – Reliability and Security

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

### Phase 10.4 – Documentation and Delivery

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

**Definition of Done:** A functional, evaluated, reproducible, and documented TEG project.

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
