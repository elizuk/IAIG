# UC1 provider fixtures

- `sec-listings.json` contains the Apple and Alphabet rows from the [SEC exchange catalog](https://www.sec.gov/files/company_tickers_exchange.json).
- `sec-apple-submissions.json` keeps the FY2024 Apple 10-K entry from [SEC submissions](https://data.sec.gov/submissions/CIK0000320193.json).
- `sec-apple-cover.html` contains the incorporation and common-stock tags from the actual [Apple FY2024 Form 10-K](https://www.sec.gov/Archives/edgar/data/320193/000032019324000123/aapl-20240928.htm).
- `sec-apple-company-facts.json` keeps five annual US-GAAP concepts and their USD rows ending September 28, 2024 from [Apple Company Facts](https://data.sec.gov/api/xbrl/companyfacts/CIK0000320193.json), including FY2025 and FY2026 comparatives. The [FY2024 cash flow statement](https://www.sec.gov/Archives/edgar/data/320193/000032019324000123/aapl-20240928.htm) shows operating cash flow of 118,254 and PP&E payments of (9,447) in millions of USD. The SEC payment tag records a positive magnitude, giving 108,807 million in calculated free cash flow.
- `massive-aapl-prev.json` contains the response fields used by the app from an unadjusted AAPL [previous-day bar](https://massive.com/docs/rest/stocks/aggregates/previous-day-bar), captured December 10, 2026 for the December 9 trade date. The independent SEC fixture covers FY2024 to provide a stable benchmark.

The FY2024 Apple 10-K, Item 8, Consolidated Statements of Operations, reports net sales of 391,035, net income of 93,736 and operating income of 123,216, in millions of USD. The fixture assertions use whole USD and accession `0000320193-24-000123`, filed November 1, 2024.

## Balance sheet verification

`sec-apple-balance-sheet.json` is a reduced [Apple SEC Company Facts](https://data.sec.gov/api/xbrl/companyfacts/CIK0000320193.json) response. It retains the CIK and ten US-GAAP concepts with their original USD observations for accession `0000320193-24-000123`, end date September 28, 2024. Labels, descriptions and unrelated rows were omitted.

The expected amounts were checked independently against [Apple's FY2024 10-K](https://www.sec.gov/Archives/edgar/data/320193/000032019324000123/aapl-20240928.htm), Item 8, consolidated balance sheets, page 31. In millions of USD, assets were 364,980 including 152,987 current, liabilities were 308,030 including 176,392 current, equity was 56,950 and cash and equivalents were 29,943. Commercial paper was 9,967. Current and noncurrent term debt were 10,912 and 85,750. The debt note reports 96,662 in term debt. The fixture includes this overlapping `LongTermDebt` observation to test its exclusion. Apple has no `ShortTermBorrowings` row for this accession and date.

For a separate semantic check, [Walmart Company Facts](https://data.sec.gov/api/xbrl/companyfacts/CIK0000104169.json) reports `ShortTermBorrowings` of USD 878,000,000 at January 31, 2024, matching the 878 million short-term borrowings line in [Walmart's FY2024 10-K](https://www.sec.gov/Archives/edgar/data/104169/000010416924000056/wmt-20240131.htm), Item 8. Walmart data is not stored in the Apple fixture. Test mutations, including added borrowing and lease rows, are synthetic.
