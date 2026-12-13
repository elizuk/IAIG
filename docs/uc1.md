# UC1 — Company investment analysis

UC1 is the target investment-analysis use case. The user enters one value, a US-listed company's name or ticker. The intended system resolves the company, gathers financial data and dated market data, and retrieves relevant SEC filings on demand. Fundamental, Market, and Risk analyze that evidence. Reviewer checks sources and contradictions before Decision synthesizes the findings. The application then saves the report and its sources in the analysis history.

## Implemented acquisition and acceptance

The CLI and FastAPI expose acquisition for eligible US-listed common stock. The listing must be confirmable from the latest original `10-K` under the [current eligibility rules](architecture.md#technical-decisions-and-trade-offs).

- A name or ticker that resolves to one eligible listing returns the issuer, verified instrument and available sourced data. A complete snapshot includes a dated close and annual USD revenue, net income and operating income.
- An unknown listing returns a lookup error. An ambiguous name returns candidate listings so the caller can refine the input with a ticker.
- A listing that fails eligibility checks returns an instrument issue. After eligibility is confirmed, a provider failure or missing fact is reported while available data is retained.

See the [acquisition flow](architecture.md#company-acquisition-workflow) and [verification commands](../README.md#cli-and-api-verification).

## Target report

- Suggest an investment horizon and explain why it fits the thesis. Assess investment risk and the potential attractiveness of the stock at the observed price.
- Summarize fundamentals, valuation, market context, key risks, and arguments for and against. State what could invalidate the thesis.
- Cite material claims and flag missing data. Distinguish the investment's risk from the uncertainty of the assessment. Mark conclusions as unsupported when the evidence is insufficient.

## Target acceptance criteria

- Given sufficient evidence, a supported company name or ticker produces a saved report with a reasoned horizon, risk and attractiveness assessment, and verifiable sources.
- An unknown company gets a clear message. An ambiguous name prompts the user to refine the same field.
- If a price or provider is unavailable, the report identifies the affected sections and retains supported findings. Without a reliable price, valuation is marked unavailable.

## Methodology and evaluation

- Use fundamental analysis with valuation and risk. Horizon criteria, risk categories, and exact metrics are still to be agreed. Avoid unsupported scores and probabilities of profit.
- Compare a plain LLM, a single agent with RAG and tools, and the multi-agent workflow using the same cases. Check facts, citations, risk coverage, unsupported claims, time, and cost.

Portfolio monitoring, screening, and trading are outside the TEG MVP. See [architecture](architecture.md) for the implementation and current status.
