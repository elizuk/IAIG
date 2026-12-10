from datetime import UTC, date, datetime
from decimal import Decimal

import httpx

from app.tools.market_data import MarketDataClient


def test_get_previous_close_returns_closing_price(monkeypatch):
    """Check the requested path and the conversion from raw JSON to a closing price."""
    # Massive provides the timestamp in milliseconds since the Unix epoch.
    session_start = datetime(2026, 12, 7, 5, tzinfo=UTC)
    timestamp_ms = int(session_start.timestamp() * 1000)

    def fake_massive_response(request):
        assert request.url.path == "/v2/aggs/ticker/AAPL/prev"
        return httpx.Response(200, json={
            "status": "OK",
            "ticker": "AAPL",
            "results": [{"T": "AAPL", "c": 195.50, "t": timestamp_ms}],
        })

    with httpx.Client(transport=httpx.MockTransport(fake_massive_response)) as http:
        monkeypatch.setattr(httpx, "get", http.get)
        client = MarketDataClient(api_key="test-key")
        price = client.get_previous_close("AAPL")

    assert price is not None
    assert price.ticker == "AAPL"
    assert price.close == Decimal("195.50")
    assert price.currency == "USD"
    assert price.session_date == date(2026, 12, 7)
    assert price.source == "Massive"


def test_get_previous_close_returns_none_when_no_price_is_available(monkeypatch):
    """An empty successful response means no price is available for that ticker."""
    def fake_massive_response(request):
        return httpx.Response(200, json={
            "status": "OK",
            "ticker": "AAPL",
            "resultsCount": 0,
            "results": [],
        })

    with httpx.Client(transport=httpx.MockTransport(fake_massive_response)) as http:
        monkeypatch.setattr(httpx, "get", http.get)
        client = MarketDataClient(api_key="test-key")
        price = client.get_previous_close("AAPL")

    assert price is None
