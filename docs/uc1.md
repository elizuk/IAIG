# UC1 — Company investment analysis

The user enters one value, a US-listed company's name or ticker. The system resolves the company, gathers financial data and dated market data, and retrieves relevant SEC filings on demand. Fundamental, Market, and Risk analyze that evidence. Reviewer checks sources and contradictions before Decision synthesizes the findings. The system saves the report and its sources in the analysis history.

## Report

- Suggest an investment horizon and explain why it fits the thesis. Assess investment risk and the potential attractiveness of the stock at the observed price.
- Summarize fundamentals, valuation, market context, key risks, and arguments for and against. State what could invalidate the thesis.
- Cite material claims and flag missing data. Distinguish the investment's risk from the uncertainty of the assessment. Mark conclusions as unsupported when the evidence is insufficient.

## Acceptance criteria

- Given sufficient evidence, a supported company name or ticker produces a saved report with a reasoned horizon, risk and attractiveness assessment, and verifiable sources.
- An unknown company gets a clear message. An ambiguous name prompts the user to refine the same field.
- If a price or provider is unavailable, the report identifies the affected sections and retains supported findings. Without a reliable price, valuation is marked unavailable.

## Methodology and evaluation

- Use fundamental analysis with valuation and risk. Horizon criteria, risk categories, and exact metrics are still to be agreed. Avoid unsupported scores and probabilities of profit.
- Compare a plain LLM, a single agent with RAG and tools, and the multi-agent workflow using the same cases. Check facts, citations, risk coverage, unsupported claims, time, and cost.

Portfolio monitoring, screening, and trading are outside the TEG MVP. See [architecture](architecture.md) for the implementation and current status.
