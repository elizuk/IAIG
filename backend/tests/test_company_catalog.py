import httpx
import pytest
from fastapi.testclient import TestClient

from app.config import get_settings
from app.main import app
from app.services import company_catalog
from app.services.company_catalog import CompanyCatalog, get_company_catalog
from app.tools.sec_edgar import COMPANY_CATALOG_URL, SecEdgarClient


@pytest.fixture
def lookup(monkeypatch, tmp_path):
    """Exercise the full lookup route with replaceable SEC responses and a temporary database."""
    responses = []
    requests = []
    monkeypatch.setenv("DATABASE_PATH", str(tmp_path / "investments.db"))
    get_settings.cache_clear()

    def handle(request):
        requests.append(request)
        return responses.pop(0)

    with httpx.Client(transport=httpx.MockTransport(handle)) as provider:
        monkeypatch.setattr(httpx, "get", provider.get)
        catalog = CompanyCatalog(SecEdgarClient("Investment Assistant test@example.com"))
        monkeypatch.setitem(app.dependency_overrides, get_company_catalog, lambda: catalog)
        responses.append(
            httpx.Response(
                200,
                json={
                    "fields": ["cik", "name", "ticker", "exchange"],
                    "data": [
                        [320193, "Apple Inc.", "AAPL", "Nasdaq"],
                        [1574085, "Apple Hospitality REIT Inc.", "APLE", "NYSE"],
                        [1652044, "Alphabet Inc.", "GOOGL", "Nasdaq"],
                        [1652044, "Alphabet Inc.", "GOOG", "Nasdaq"],
                        [1067983, "Berkshire Hathaway Inc.", "BRK-B", "NYSE"],
                        [1, "Example OTC", "EXOT", "OTC"],
                        [2, "Example unlisted", "EXUN", None],
                    ],
                },
            )
        )

        with TestClient(app) as client:
            yield client, responses, requests
    get_settings.cache_clear()


def resolve(client, query):
    return client.get("/api/v1/companies/resolve", params={"query": query})


def test_name_and_ticker_share_a_cached_sec_listing(lookup):
    client, _, requests = lookup
    name = resolve(client, "Apple")
    ticker = resolve(client, " aapl ")
    assert name.status_code == ticker.status_code == 200
    assert (
        name.json()
        == ticker.json()
        == {"name": "Apple Inc.", "ticker": "AAPL", "exchange": "Nasdaq", "cik": "0000320193"}
    )
    assert len(requests) == 1
    assert str(requests[0].url) == COMPANY_CATALOG_URL
    assert requests[0].headers["User-Agent"] == "Investment Assistant test@example.com"


def test_multiple_share_classes_require_a_ticker(lookup):
    client, _, _ = lookup
    response = resolve(client, "Alphabet")
    assert response.status_code == 409
    assert {match["ticker"] for match in response.json()["detail"]["matches"]} == {"GOOG", "GOOGL"}
    assert resolve(client, "BRK.B").json()["ticker"] == "BRK-B"


@pytest.mark.parametrize("query", ["ZZZ_TEST", "EXOT", "EXUN"])
def test_unknown_or_unlisted_company_returns_not_found(lookup, query):
    client, _, _ = lookup
    assert resolve(client, query).status_code == 404


def test_blank_input_does_not_contact_sec(lookup):
    client, _, requests = lookup
    assert resolve(client, "  ").status_code == 422
    assert requests == []


def test_invalid_rows_do_not_block_valid_listings(lookup, caplog):
    client, responses, _ = lookup
    responses[0] = httpx.Response(
        200,
        json={
            "fields": ["cik", "name", "ticker", "exchange"],
            "data": [
                [12, "Incomplete company"],
                [13, "Invalid exchange", "BAD", 123],
                [320193, "Apple Inc.", "AAPL", "Nasdaq"],
            ],
        },
    )

    assert resolve(client, "AAPL").status_code == 200
    assert resolve(client, "BAD").status_code == 404
    assert "Skipped 2 invalid rows" in caplog.text


def test_unavailable_catalog_retries_after_cooldown(lookup, monkeypatch):
    client, responses, requests = lookup
    for _ in range(3):
        responses.insert(0, httpx.Response(503))
    monkeypatch.setattr(company_catalog, "monotonic", lambda: 10)
    assert resolve(client, "AAPL").status_code == 503
    assert resolve(client, "AAPL").status_code == 503
    assert len(requests) == 3
    monkeypatch.setattr(company_catalog, "monotonic", lambda: 71)
    assert resolve(client, "AAPL").status_code == 200


def test_invalid_refresh_preserves_the_last_good_catalog(lookup, monkeypatch):
    """Advance the cache clock to cover a failed refresh and later recovery."""
    client, responses, requests = lookup
    now = 10
    updated_data = responses[0].json()
    monkeypatch.setattr(company_catalog, "monotonic", lambda: now)
    assert resolve(client, "Apple").status_code == 200
    responses.append(httpx.Response(200, json={"data": []}))
    now += company_catalog.CATALOG_REFRESH_SECONDS
    assert resolve(client, "Apple").status_code == 200
    assert resolve(client, "AAPL").status_code == 200
    missing = resolve(client, "NEWX")
    assert missing.status_code == 503
    assert "Could not refresh" in missing.json()["detail"]
    assert len(requests) == 2

    updated_data["data"].append([42, "New Example Inc.", "NEWX", "NYSE"])
    responses.append(httpx.Response(200, json=updated_data))
    now += company_catalog.CATALOG_RETRY_SECONDS
    assert resolve(client, "NEWX").status_code == 200
    assert resolve(client, "ZZZ_TEST").status_code == 404
