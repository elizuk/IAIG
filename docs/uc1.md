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

## Data acquisition

- The SEC catalog resolves the name or ticker. When a name matches multiple listings, specify a ticker to select the share class. The CIK identifies the registrant for financial data. The ticker and exchange identify the instrument for market data.
- The acquisition service opens the latest original 10-K from recent EDGAR submissions. It requires the ticker, matching exchange, a common-stock title and an incorporation jurisdiction in a US state or DC on the filing cover. A missing or ambiguous cover-page match prevents instrument-level acquisition. A new or renamed listing may require an updated filing to confirm it.
- The Massive snapshot keeps one unadjusted previous-day aggregate close in USD. It validates the returned ticker, price and New York trade date, including the overnight start for sessions from December 7, 2026. A valid date comes from the daily bar and is checked for weekends and future dates. Market-data errors and empty results appear as issues. [Massive endpoint](https://massive.com/docs/rest/stocks/aggregates/previous-day-bar) · [Massive trade dates](https://massive.com/blog/us-equities-move-to-23-5-trading)
- Company Facts contributes revenue, net income and operating income from standard US-GAAP tags in USD. The original 10-K accession, filing date and fiscal year end identify the selected disclosure. Date spans distinguish full years from quarters and year-to-date observations. Identical repeat rows collapse, conflicting rows for the selected concept are withheld, and later comparative rows and amendments are outside this snapshot. No currency conversion or quarterly calculation is applied. [SEC Company Facts API](https://www.sec.gov/search-filings/edgar-application-programming-interfaces)
- Each financial fact links to the filing and XBRL tag. Verification links to the cover page, and the price links to the Massive endpoint. The JSON is available via CLI and FastAPI before the analytical workflow.

## Methodology and evaluation

- Use fundamental analysis with valuation and risk. Horizon criteria, risk categories, and exact metrics are still to be agreed. Avoid unsupported scores and probabilities of profit.
- Compare a plain LLM, a single agent with RAG and tools, and the multi-agent workflow using the same cases. Check facts, citations, risk coverage, unsupported claims, time, and cost.

Portfolio monitoring, screening, and trading are outside the TEG MVP. See [architecture](architecture.md) for the implementation and current status.
