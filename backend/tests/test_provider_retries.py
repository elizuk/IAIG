from datetime import UTC, datetime
from decimal import Decimal

import httpx

from app.tools.http import PROVIDER_MAX_ATTEMPTS
from app.tools.market_data import MarketDataClient, MarketDataUnavailable
from app.tools.sec_edgar import COMPANY_CATALOG_URL, SecCatalogUnavailable, SecEdgarClient


def _response(status, *, url, **kwargs):
    return httpx.Response(status, request=httpx.Request("GET", url), **kwargs)


def _price_response():
    session_start = datetime(2024, 12, 9, 5, tzinfo=UTC)
    timestamp_ms = int(session_start.timestamp() * 1000)
    return _response(
        200,
        url="https://api.massive.com/v2/aggs/ticker/AAPL/prev",
        json={
            "status": "OK",
            "ticker": "AAPL",
            "results": [{"T": "AAPL", "c": 195.50, "t": timestamp_ms}],
        },
    )


def test_market_timeout_then_success_returns_the_close(monkeypatch):
    attempts = {"count": 0}

    def fake_get(*args, **kwargs):
        attempts["count"] += 1
        if attempts["count"] == 1:
            raise httpx.ReadTimeout("fixture-key")
        return _price_response()

    monkeypatch.setattr(httpx, "get", fake_get)
    price = MarketDataClient(api_key="fixture-key").get_previous_close("AAPL")

    assert attempts["count"] == 2
    assert price is not None
    assert price.close == Decimal("195.50")


def test_market_retries_stop_after_the_attempt_limit(monkeypatch):
    attempts = {"count": 0}

    def fake_get(*args, **kwargs):
        attempts["count"] += 1
        raise httpx.ReadTimeout("fixture-key")

    monkeypatch.setattr(httpx, "get", fake_get)
    try:
        MarketDataClient(api_key="fixture-key").get_previous_close("AAPL")
    except MarketDataUnavailable as error:
        assert error.code == "timeout"
        assert "fixture-key" not in str(error)
    else:
        raise AssertionError("Expected the timeout to remain after bounded retries.")

    assert attempts["count"] == PROVIDER_MAX_ATTEMPTS


def test_market_auth_errors_are_not_retried(monkeypatch):
    attempts = {"count": 0}

    def fake_get(*args, **kwargs):
        attempts["count"] += 1
        return _response(
            401,
            url="https://api.massive.com/v2/aggs/ticker/AAPL/prev",
            text="provider body with fixture-key",
        )

    monkeypatch.setattr(httpx, "get", fake_get)
    try:
        MarketDataClient(api_key="fixture-key").get_previous_close("AAPL")
    except MarketDataUnavailable as error:
        assert error.code == "invalid_api_key"
    else:
        raise AssertionError("Expected the authentication error to fail immediately.")

    assert attempts["count"] == 1


def test_sec_catalog_retries_a_transient_status(monkeypatch):
    attempts = {"count": 0}

    def fake_get(url, **kwargs):
        attempts["count"] += 1
        assert url == COMPANY_CATALOG_URL
        if attempts["count"] == 1:
            return _response(503, url=COMPANY_CATALOG_URL)
        return _response(
            200,
            url=COMPANY_CATALOG_URL,
            json={
                "fields": ["cik", "name", "ticker", "exchange"],
                "data": [[320193, "Apple Inc.", "AAPL", "Nasdaq"]],
            },
        )

    monkeypatch.setattr(httpx, "get", fake_get)
    listings = SecEdgarClient("Investment Assistant test@example.com").list_companies()

    assert attempts["count"] == 2
    assert listings[0].ticker == "AAPL"


def test_sec_catalog_gives_up_after_repeated_transient_errors(monkeypatch):
    attempts = {"count": 0}

    def fake_get(*args, **kwargs):
        attempts["count"] += 1
        return _response(503, url=COMPANY_CATALOG_URL)

    monkeypatch.setattr(httpx, "get", fake_get)
    try:
        SecEdgarClient("Investment Assistant test@example.com").list_companies()
    except SecCatalogUnavailable:
        pass
    else:
        raise AssertionError("Expected the catalog to stay unavailable after retries.")

    assert attempts["count"] == PROVIDER_MAX_ATTEMPTS
