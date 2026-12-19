import httpx
import pytest

from app.tools import sec_edgar


APPLE_COVER = """
<ix:nonNumeric name="dei:TradingSymbol" contextRef="apple">AAPL</ix:nonNumeric>
<ix:nonNumeric name="dei:Security12bTitle" contextRef="apple">Common Stock</ix:nonNumeric>
<ix:nonNumeric name="dei:SecurityExchangeName" contextRef="apple">Nasdaq</ix:nonNumeric>
"""

# Interleave two contexts to ensure the parser pairs fields by contextRef, regardless of tag order.
ALPHABET_COVER = """
<ix:nonNumeric name="dei:Security12bTitle" contextRef="ordinary">Class A Common Stock</ix:nonNumeric>
<ix:nonNumeric name="dei:TradingSymbol" contextRef="preferred">GOOGM</ix:nonNumeric>
<ix:nonNumeric name="dei:TradingSymbol" contextRef="ordinary">GOOGL</ix:nonNumeric>
<ix:nonNumeric name="dei:Security12bTitle" contextRef="preferred">Depositary Shares representing Preferred Stock</ix:nonNumeric>
<ix:nonNumeric name="dei:SecurityExchangeName" contextRef="ordinary">Nasdaq</ix:nonNumeric>
<ix:nonNumeric name="dei:SecurityExchangeName" contextRef="preferred">Nasdaq</ix:nonNumeric>
"""


@pytest.mark.parametrize(
    (
        "html",
        "ticker",
        "filing_url",
        "accession_number",
        "status",
        "instrument_type",
        "security_title",
    ),
    [
        pytest.param(
            APPLE_COVER,
            "AAPL",
            "https://www.sec.gov/Archives/edgar/data/320193/000032019325000079/aapl-20250927.htm",
            "0000320193-25-000079",
            "confirmed",
            "common_stock",
            "Common Stock",
            id="common-stock",
        ),
        pytest.param(
            ALPHABET_COVER,
            "GOOGM",
            "https://www.sec.gov/Archives/edgar/data/1652044/000165204426000084/goog-20260930.htm",
            "0001652044-26-000084",
            "unsupported",
            None,
            "Depositary Shares representing Preferred Stock",
            id="preferred-with-nearby-common-stock",
        ),
    ],
)
def test_verify_instrument_type_uses_the_matching_sec_context(
    html, ticker, filing_url, accession_number, status, instrument_type, security_title
):
    """Verify the classification and the filing reference behind the selected title."""
    result = sec_edgar.verify_instrument_type(
        html, ticker=ticker, filing_url=filing_url, accession_number=accession_number
    )

    assert result.ticker == ticker
    assert result.status == status
    assert result.instrument_type == instrument_type
    assert result.security_title == security_title
    assert result.evidence.source == "SEC EDGAR"
    assert str(result.evidence.url) == filing_url
    assert result.evidence.accession_number == accession_number
    assert ticker in result.evidence.locator
    assert "dei:Security12bTitle" in result.evidence.locator


def test_verify_filing_instrument_downloads_apple_report_and_preserves_evidence(monkeypatch):
    document_url = (
        "https://www.sec.gov/Archives/edgar/data/320193/000032019326000026/aapl-20260926.htm"
    )
    filing = sec_edgar.FilingReference(
        cik="0000320193",
        form="10-K",
        accession_number="0000320193-26-000026",
        filed_on="2026-11-03",
        report_date="2026-09-26",
        url=document_url,
    )
    client = sec_edgar.SecEdgarClient(user_agent="Investment Assistant test@example.com")

    # Serve the fixture only for the selected filing's document URL.
    def fake_sec_response(request):
        assert request.method == "GET"
        assert str(request.url) == document_url
        assert request.headers["User-Agent"] == client.user_agent
        return httpx.Response(200, text=APPLE_COVER)

    with httpx.Client(transport=httpx.MockTransport(fake_sec_response)) as http:
        monkeypatch.setattr(sec_edgar.httpx, "get", http.get)
        result = client.verify_filing_instrument(filing, ticker="AAPL")

    assert result.ticker == "AAPL"
    assert result.status == "confirmed"
    assert result.instrument_type == "common_stock"
    assert result.evidence is not None
    assert str(result.evidence.url) == document_url
    assert result.evidence.accession_number == filing.accession_number
    assert result.evidence.filed_on == filing.filed_on
    assert "contextRef=apple" in (result.evidence.locator or "")
