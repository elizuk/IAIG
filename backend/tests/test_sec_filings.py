from datetime import date

import httpx

from app.tools.sec_edgar import SecEdgarClient


def test_get_latest_10k_selects_the_most_recent_annual_filing(monkeypatch):
    cik = "0000320193"
    # Put the correct filing last to test date selection independently of row order.
    submissions = {
        "filings": {
            "recent": {
                "form": ["8-K", "10-K", "10-K"],
                "accessionNumber": [
                    "0001140361-26-042798",
                    "0000320193-25-000079",
                    "0000320193-26-000026",
                ],
                "filingDate": ["2026-11-09", "2025-10-31", "2026-11-03"],
                "reportDate": ["2026-11-05", "2025-09-27", "2026-09-26"],
                "primaryDocument": [
                    "ef20085077_8k.htm",
                    "aapl-20250927.htm",
                    "aapl-20260926.htm",
                ],
            }
        }
    }

    def fake_sec_response(request):
        assert str(request.url) == f"https://data.sec.gov/submissions/CIK{cik}.json"
        return httpx.Response(200, json=submissions)

    with httpx.Client(transport=httpx.MockTransport(fake_sec_response)) as http:
        monkeypatch.setattr(httpx, "get", http.get)
        client = SecEdgarClient(user_agent="Investment Assistant test@example.com")
        filing = client.get_latest_10k(cik)

    assert filing is not None
    assert filing.form == "10-K"
    assert filing.accession_number == "0000320193-26-000026"
    assert filing.filed_on == date(2026, 11, 3)
    assert filing.report_date == date(2026, 9, 26)
    assert str(filing.url) == (
        "https://www.sec.gov/Archives/edgar/data/"
        "320193/000032019326000026/aapl-20260926.htm"
    )
