# UC1 provider fixtures

- `sec-listings.json` contains the Apple and Alphabet rows from the [SEC exchange catalog](https://www.sec.gov/files/company_tickers_exchange.json).
- `sec-apple-submissions.json` keeps the FY2024 Apple 10-K entry from [SEC submissions](https://data.sec.gov/submissions/CIK0000320193.json).
- `sec-apple-cover.html` contains the incorporation and common-stock tags from the actual [Apple FY2024 Form 10-K](https://www.sec.gov/Archives/edgar/data/320193/000032019324000123/aapl-20240928.htm).
- `sec-apple-company-facts.json` keeps the three US-GAAP concepts and their USD rows ending September 28, 2024 from [Apple Company Facts](https://data.sec.gov/api/xbrl/companyfacts/CIK0000320193.json). The extract includes the comparative disclosures in FY2025 and FY2026 filings.
- `massive-aapl-prev.json` contains the response fields used by the app from an unadjusted AAPL [previous-day bar](https://massive.com/docs/rest/stocks/aggregates/previous-day-bar), captured December 10, 2026 for the December 9 trade date. The independent SEC fixture covers FY2024 to provide a stable benchmark.

The FY2024 Apple 10-K, Item 8, Consolidated Statements of Operations, reports net sales of 391,035, net income of 93,736 and operating income of 123,216, in millions of USD. The fixture assertions use whole USD and accession `0000320193-24-000123`, filed November 1, 2024.
