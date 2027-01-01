# UC1 — Company investment analysis

UC1 is the target investment-analysis use case. The user enters one value, a US-listed company's name or ticker. The intended system resolves the company, gathers financial data and dated market data, and retrieves relevant SEC filings on demand. Fundamental, Market, and Risk analyze that evidence. Reviewer checks sources and contradictions before Decision synthesizes the findings. The application then saves the report and its sources in the analysis history.

## User problem and solution

The target user is someone assessing one US-listed operating company for a medium- or long-term holding decision. They need a reasoned view of investment horizon, risk, and attractiveness at the observed price, with sources they can check. Today that work is split across SEC filings, market prices, and hand-built calculations. Reported figures, filing narrative, and data gaps are easy to mix together, and a conclusion can look firmer than the evidence allows.

The target report uses one dated snapshot and indicators calculated in Python. The report suggests a horizon, assesses risk and attractiveness, cites material claims, and marks missing or conflicting data. Unknown and ambiguous names get a clear lookup result. Unsupported instruments stay outside the analysis.

GenAI is used for interpretation, comparison, and synthesis: reading relevant filing passages, weighing fundamental, market, and risk findings, checking contradictions, and writing the thesis with its limits. Deterministic code remains responsible for lookup, eligibility, financial calculations, evidence identifiers, and numerical checks. A plain language-model answer is not enough for UC1, because material claims must stay tied to verifiable sources and calculated values.

## Implemented acquisition and acceptance

The CLI and FastAPI return a shared `AnalysisContext` for eligible US-listed common stock. The listing must be confirmable from the latest original `10-K` under the [current eligibility rules](architecture.md#technical-decisions-and-trade-offs).

- A name or ticker that resolves to one eligible listing returns the issuer, verified instrument and available sourced data. A complete snapshot includes a dated close and annual USD revenue, net income, operating income, operating cash flow and capital expenditure. It reports free cash flow and its margin, plus profitability and consecutive annual changes across up to three fiscal years. Repeated source references share an evidence ID.
- With Company Facts available, the snapshot also reports total debt, net debt, debt-to-equity and current ratio for the selected annual filing. The `annual_pe` indicator uses the latest original 10-K's diluted EPS and the dated close. Each indicator has its own availability status and supporting inputs.
- An unknown listing returns a lookup error. An ambiguous name returns candidate listings so the caller can refine the input with a ticker.
- A listing that fails eligibility checks returns an instrument issue. After verification, missing, conflicting, stale and unsupported inputs are flagged while supported results remain available.

The [CLI Fundamental prototype](architecture.md#fundamental-prototype) resolves model-selected financial facts in Python and checks references on qualitative claims. The full report remains planned. See the [acquisition flow](architecture.md#company-acquisition-workflow) and [verification commands](../README.md#cli-and-api-verification).

## Target report

- Suggest an investment horizon and explain why it fits the thesis. Assess investment risk and the potential attractiveness of the stock at the observed price.
- Summarize fundamentals, valuation, market context, key risks, and arguments for and against. State what could invalidate the thesis.
- Cite material claims and flag missing data. Distinguish the investment's risk from the uncertainty of the assessment. Mark conclusions as unsupported when the evidence is insufficient.

## Target acceptance criteria

- Given sufficient evidence, a supported company name or ticker produces a saved report with a reasoned horizon, risk and attractiveness assessment, and verifiable sources.
- An unknown company gets a clear message. An ambiguous name prompts the user to refine the same field.
- If a price or provider is unavailable, the report identifies the affected sections and retains supported findings. Without a reliable price, valuation is marked unavailable.

## Methodology and evaluation

### Investment approach

Use fundamental analysis supported by market analysis and risk assessment. Focus on medium- and long-term investment in supported common stocks of US-incorporated companies. Use up to three comparable annual fiscal periods where available. Prioritize simplicity, usefulness, explainability, and verifiable evidence.

### Analysis areas

| Area | Metrics and evidence |
| --- | --- |
| Growth | Year-over-year revenue growth and changes in net income and operating income |
| Profitability | Net profit margin and operating margin |
| Financial health | Total debt, net debt, debt-to-equity ratio, and current ratio |
| Cash flow | Free cash flow and free cash flow margin |
| Valuation | P/E from the observed share price divided by the latest available annual diluted EPS, using compatible share-class and split-adjustment bases. This annual multiple is distinct from trailing-twelve-month P/E and alone supports no valuation judgment or recommendation. |
| Market and business outlook | One-month, three-month and one-year price returns, annualized volatility, maximum drawdown and distance from the 52-week closing high. Use SEC filings to assess the business model, growth opportunities, competitive position, material events and risks. |

The [market calculator](architecture.md#daily-market-indicators) uses split-adjusted closes. Price returns exclude reinvested dividends. Closing-price drawdowns can miss intraday losses. These indicators are pending snapshot integration.

### Qualitative assessment

Base each assessment on evidence and explain its rationale. Use qualitative categories in place of weighted numerical scores.

| Investment attractiveness | Meaning |
| --- | --- |
| `FAVORABLE` | Evidence supports a positive investment thesis and provides sufficient valuation context. |
| `WATCHLIST` | The investment is potentially interesting, with material reservations. |
| `UNFAVORABLE` | Supported evidence weighs against the investment. |
| `INSUFFICIENT_DATA` | The evidence cannot support a reliable attractiveness assessment. |

Rate identified investment risks as `LOW`, `MODERATE`, `HIGH`, or `UNKNOWN`. Even a `LOW` risk investment carries risk. Assess uncertainty separately through confidence, which describes evidence quality independently of the likelihood of investment success.

| Assessment confidence | Meaning |
| --- | --- |
| `LOW` | Material gaps, stale data, or unresolved contradictions |
| `MODERATE` | Sufficient evidence for a qualified assessment, with meaningful limitations |
| `HIGH` | Broad, reliable, relevant, and consistent evidence |

Derive the investment horizon from the thesis. Use **medium-term** for at least 1 year and less than 3 years, **long-term** for 3 to 5 years inclusive, and **extended long-term** for more than 5 years. Use **undetermined** when the evidence cannot justify a horizon.

### Analysis constraints

- Calculate financial indicators deterministically in Python. Use LLMs for interpretation, qualitative reasoning, and synthesis.
- Preserve input values, reporting periods, units, formulas, and evidence. Leave missing values unset, and use zero only when the input supports it. Mark mathematically invalid or economically inappropriate indicators as unavailable.
- Require a reliable price and sufficient supporting evidence for a definitive attractiveness assessment. Exclude unsupported target prices, profit probabilities, and numerical investment scores.
- Interpret indicators in the context of the company's business and industry. Flag cases where the general methodology is inappropriate, particularly financial institutions and other specialized industries.

### Evaluation

Initially focus on non-financial operating companies. Use the same cases and freeze input snapshots and document versions for reproducibility. The four variants in [Phase 10](../plan.md#phase-102--comparative-evaluation) are a plain LLM, a single agent without RAG, a single agent with RAG, and the complete multi-agent workflow with RAG. Compare factual and calculation correctness, source attribution and evidence quality, risk coverage, unsupported claims, report completeness, execution time, and cost. The [evaluation runner](evaluation.md) covers the first three variants.

Portfolio monitoring, screening, and trading are outside the TEG MVP. See [architecture](architecture.md) for the implementation and current status.
