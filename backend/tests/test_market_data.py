from datetime import UTC, date, datetime
from decimal import Decimal

import httpx
import pytest

from app.tools.market_data import MarketDataClient, MarketDataUnavailable


def test_get_previous_close_returns_closing_price(monkeypatch):
    """Check the requested path and the conversion from raw JSON to a closing price."""
    # Massive provides the timestamp in milliseconds since the Unix epoch.
    session_start = datetime(2024, 12, 9, 5, tzinfo=UTC)
    timestamp_ms = int(session_start.timestamp() * 1000)

    def fake_massive_response(request):
        assert request.url.path == "/v2/aggs/ticker/AAPL/prev"
        return httpx.Response(
            200,
            json={
                "status": "OK",
                "ticker": "AAPL",
                "results": [{"T": "AAPL", "c": 195.50, "t": timestamp_ms}],
            },
        )

    with httpx.Client(transport=httpx.MockTransport(fake_massive_response)) as http:
        monkeypatch.setattr(httpx, "get", http.get)
        client = MarketDataClient(api_key="test-key")
        price = client.get_previous_close("AAPL")

    assert price is not None
    assert price.ticker == "AAPL"
    assert price.close == Decimal("195.50")
    assert price.currency == "USD"
    assert price.session_date == date(2024, 12, 9)
    assert price.source == "Massive"


def test_get_previous_close_returns_none_when_no_price_is_available(monkeypatch):
    """An empty successful response means no price is available for that ticker."""

    def fake_massive_response(request):
        return httpx.Response(
            200,
            json={
                "status": "OK",
                "ticker": "AAPL",
                "resultsCount": 0,
                "results": [],
            },
        )

    with httpx.Client(transport=httpx.MockTransport(fake_massive_response)) as http:
        monkeypatch.setattr(httpx, "get", http.get)
        client = MarketDataClient(api_key="test-key")
        price = client.get_previous_close("AAPL")

    assert price is None


@pytest.mark.parametrize(
    ("status", "code"),
    [
        (401, "invalid_api_key"),
        (403, "access_denied"),
        (429, "rate_limited"),
        (500, "provider_error"),
    ],
)
def test_http_errors_have_safe_codes(monkeypatch, status, code):
    with httpx.Client(
        transport=httpx.MockTransport(
            lambda request: httpx.Response(status, text="provider body with fixture-key")
        )
    ) as http:
        monkeypatch.setattr(httpx, "get", http.get)
        with pytest.raises(MarketDataUnavailable) as error:
            MarketDataClient(api_key="fixture-key").get_previous_close("AAPL")
    assert error.value.code == code
    assert "fixture-key" not in str(error.value)


def test_timeout(monkeypatch):
    def timeout(*args, **kwargs):
        raise httpx.ReadTimeout("fixture-key")

    monkeypatch.setattr(httpx, "get", timeout)
    with pytest.raises(MarketDataUnavailable) as error:
        MarketDataClient(api_key="fixture-key").get_previous_close("AAPL")
    assert error.value.code == "timeout"


@pytest.mark.parametrize(
    "bar",
    [
        {"T": "MSFT", "c": 50, "t": 1733720400000},
        {"c": 50, "t": 1733720400000},
        {"T": "AAPL", "c": 0, "t": 1733720400000},
        {"T": "AAPL", "c": -1, "t": 1733720400000},
        {"T": "AAPL", "c": "50", "t": 1733720400000},
        {"T": "AAPL", "c": 50, "t": True},
        {"T": "AAPL", "c": 50, "t": 1733720400},  # Seconds instead of milliseconds.
        {"T": "AAPL", "c": 50, "t": 1733634000000},  # Sunday ET.
        {"T": "AAPL", "c": 50, "t": 4102520400000},  # Future session.
    ],
)
def test_invalid_bar(monkeypatch, bar):
    monkeypatch.setattr(
        httpx,
        "get",
        lambda *args, **kwargs: httpx.Response(
            200,
            json={"status": "OK", "resultsCount": 1, "results": [bar]},
            request=httpx.Request("GET", "https://api.massive.com"),
        ),
    )
    with pytest.raises(MarketDataUnavailable) as error:
        MarketDataClient(api_key="fixture-key").get_previous_close("AAPL")
    assert error.value.code == "invalid_response"


@pytest.mark.parametrize(
    "content",
    [
        "not-json",
        '{"status":"OK","ticker":"MSFT","results":[]}',
        '{"status":"OK","resultsCount":1,"results":[]}',
        '{"status":"OK","results":[{"T":"AAPL","c":NaN,"t":1733720400000}]}',
        '{"status":"OK","adjusted":true,"results":[]}',
    ],
)
def test_invalid_response(monkeypatch, content):
    monkeypatch.setattr(
        httpx,
        "get",
        lambda *args, **kwargs: httpx.Response(
            200,
            text=content,
            request=httpx.Request("GET", "https://api.massive.com"),
        ),
    )
    with pytest.raises(MarketDataUnavailable) as error:
        MarketDataClient(api_key="fixture-key").get_previous_close("AAPL")
    assert error.value.code == "invalid_response"
