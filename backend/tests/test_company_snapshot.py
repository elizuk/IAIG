import json
from decimal import Decimal
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from app import cli
from app.main import app
from app.services.company_catalog import CompanyCatalog
from app.services.company_snapshot import CompanySnapshotService, get_company_snapshot_service
from app.tools.market_data import MarketDataClient
from app.tools.sec_edgar import SecEdgarClient

FIXTURES = Path(__file__).parent / "fixtures"
APPLE_FILING = "/Archives/edgar/data/320193/000032019324000123/aapl-20240928.htm"
PATHS = {
    "/files/company_tickers_exchange.json": "sec-listings.json",
    "/submissions/CIK0000320193.json": "sec-apple-submissions.json",
    APPLE_FILING: "sec-apple-cover.html",
    "/api/xbrl/companyfacts/CIK0000320193.json": "sec-apple-company-facts.json",
    "/v2/aggs/ticker/AAPL/prev": "massive-aapl-prev.json",
}


@pytest.fixture
def snapshot_api(monkeypatch):
    calls = []
    overrides = {}

    def provider(request):
        path = request.url.path
        calls.append(path)
        name = PATHS[path]
        if request.url.host == "api.massive.com":
            assert request.headers["Authorization"] == "Bearer fixture-key"
            assert request.url.params["adjusted"] == "false"
        else:
            assert request.headers["User-Agent"] == "UC1 test admin@example.com"
        if path in overrides:
            return overrides[path]
        return httpx.Response(200, content=(FIXTURES / name).read_bytes())

    sec = SecEdgarClient(user_agent="UC1 test admin@example.com")
    service = CompanySnapshotService(
        CompanyCatalog(sec), sec, MarketDataClient(api_key="fixture-key")
    )
    monkeypatch.setitem(app.dependency_overrides, get_company_snapshot_service, lambda: service)
    monkeypatch.setattr(cli, "get_company_snapshot_service", lambda: service)
    with httpx.Client(transport=httpx.MockTransport(provider)) as http, TestClient(app) as api:
        monkeypatch.setattr(httpx, "get", http.get)
        yield api, calls, overrides


@pytest.mark.parametrize(
    "cover_exchange",
    [
        "The Nasdaq Stock Market LLC",
        "The Nasdaq Global Select Market",
        "The Nasdaq Global Market",
        "The Nasdaq Capital Market",
        "Nasdaq Global Select Market",
        "NASDAQ STOCK MARKET, LLC",
    ],
)
def test_name_ticker_and_cli_use_the_same_snapshot(snapshot_api, capsys, cover_exchange):
    api, calls, overrides = snapshot_api
    cover = (FIXTURES / "sec-apple-cover.html").read_text(encoding="utf-8")
    overrides[APPLE_FILING] = httpx.Response(
        200, text=cover.replace("The Nasdaq Stock Market LLC", cover_exchange)
    )
    response = api.get("/api/v1/companies/snapshot", params={"query": "Apple Inc."})
    assert response.status_code == 200
    by_name = response.json()
    assert len(calls) == len(PATHS) and set(calls) == set(PATHS)
    by_ticker = api.get("/api/v1/companies/snapshot", params={"query": "AAPL"}).json()
    assert cli.main(["AAPL"]) == 0
    console = json.loads(capsys.readouterr().out)
    for snapshot in (by_name, by_ticker, console):
        assert snapshot.pop("gathered_at")
    assert by_name == by_ticker == console
    assert by_name["company"]["cik"] == "0000320193"
    assert by_name["instrument"] == {
        "ticker": "AAPL",
        "exchange": "Nasdaq",
        "instrument_type": "common_stock",
    }
    assert by_name["instrument_verification"]["incorporation_jurisdiction"] == "California"
    assert by_name["instrument_verification"]["exchange"] == cover_exchange
    price = by_name["closing_price"]
    assert (price["ticker"], price["close"], price["currency"], price["session_date"]) == (
        "AAPL",
        "352.27",
        "USD",
        "2026-12-09",
    )
    assert price["evidence"]["url"].endswith("/AAPL/prev?adjusted=false")
    assert by_name["issues"] == []
    # This annual extract has no balances, but the filing date boundary is known.
    assert len(by_name["financial_health"]) == 4
    for result in by_name["financial_health"]:
        assert result["period_end"] == "2024-09-28"
        assert result["status"] == "unavailable" and result["value"] is None
        assert result["reason"]

    # Cross-checked against Item 8, Consolidated Statements of Operations, Apple FY2024 Form 10-K.
    assert {fact["metric"]: fact["value"] for fact in by_name["financial_facts"]} == {
        "revenue": "391035000000",
        "net_income": "93736000000",
        "operating_income": "123216000000",
        "operating_cash_flow": "118254000000",
        "capital_expenditure": "9447000000",
    }
    for fact in by_name["financial_facts"]:
        assert (fact["unit"], fact["period_start"], fact["period_end"], fact["fiscal_year"]) == (
            "USD",
            "2023-10-01",
            "2024-09-28",
            2024,
        )
        assert fact["evidence"]["accession_number"] == "0000320193-24-000123"
        assert fact["evidence"]["filed_on"] == "2024-11-01"
        assert fact["evidence"]["url"] == f"https://www.sec.gov{APPLE_FILING}"


@pytest.mark.parametrize(
    ("query", "status", "code"),
    [
        ("NoSuchTicker", 404, "unknown_listing"),
        ("Alphabet", 409, "ambiguous_listing"),
    ],
)
def test_lookup_requires_one_listing(snapshot_api, query, status, code):
    api, calls, _ = snapshot_api
    response = api.get("/api/v1/companies/snapshot", params={"query": query})
    assert response.status_code == status
    assert response.json()["detail"]["code"] == code
    if status == 409:
        assert {match["ticker"] for match in response.json()["detail"]["matches"]} == {
            "GOOG",
            "GOOGL",
        }
    assert calls == ["/files/company_tickers_exchange.json"]


@pytest.mark.parametrize(
    ("original", "replacement", "code"),
    [
        ("California", "British Columbia", "unsupported_instrument"),
        ("Common Stock", "Warrants to buy Common Stock", "unsupported_instrument"),
        ("The Nasdaq Stock Market LLC", "NYSE", "unconfirmed_instrument"),
        ("The Nasdaq Stock Market LLC", "Nasdaq BX", "unconfirmed_instrument"),
        ("The Nasdaq Stock Market LLC", "Nasdaq Stockholm", "unconfirmed_instrument"),
        ("California", "", "unconfirmed_instrument"),
    ],
)
def test_unverified_instrument_has_no_price_or_facts(snapshot_api, original, replacement, code):
    api, calls, overrides = snapshot_api
    cover = (FIXTURES / "sec-apple-cover.html").read_text()
    overrides[APPLE_FILING] = httpx.Response(200, text=cover.replace(original, replacement))
    snapshot = api.get("/api/v1/companies/snapshot", params={"query": "AAPL"}).json()
    assert snapshot["instrument"] is None
    assert snapshot["closing_price"] is None and snapshot["financial_facts"] == []
    assert snapshot["issues"][0]["code"] == code
    assert calls == [
        "/files/company_tickers_exchange.json",
        "/submissions/CIK0000320193.json",
        APPLE_FILING,
    ]


def test_provider_failure_preserves_facts_and_cli_returns_partial_json(snapshot_api, capsys):
    _, _, overrides = snapshot_api
    overrides["/v2/aggs/ticker/AAPL/prev"] = httpx.Response(429)
    assert cli.main(["AAPL"]) == 1
    snapshot = json.loads(capsys.readouterr().out)
    assert snapshot["closing_price"] is None
    assert len(snapshot["financial_facts"]) == 5
    assert snapshot["cash_flow"][0]["value"] == "108807000000"
    assert snapshot["issues"][0]["code"] == "rate_limited"


def test_company_facts_cik_mismatch_preserves_price(snapshot_api):
    api, _, overrides = snapshot_api
    overrides["/api/xbrl/companyfacts/CIK0000320193.json"] = httpx.Response(
        200, json={"cik": 1, "facts": {}}
    )
    snapshot = api.get("/api/v1/companies/snapshot", params={"query": "AAPL"}).json()
    assert snapshot["closing_price"]["ticker"] == "AAPL"
    assert snapshot["financial_facts"] == []
    assert snapshot["issues"][0]["code"] == "company_facts_unavailable"
    assert snapshot["financial_health"] == []
    assert snapshot["cash_flow"] == []


def test_missing_capex_preserves_operating_cash_flow_in_cli(snapshot_api, capsys):
    _, _, overrides = snapshot_api
    payload = json.loads((FIXTURES / "sec-apple-company-facts.json").read_bytes())
    del payload["facts"]["us-gaap"]["PaymentsToAcquirePropertyPlantAndEquipment"]
    overrides["/api/xbrl/companyfacts/CIK0000320193.json"] = httpx.Response(200, json=payload)

    assert cli.main(["AAPL"]) == 1
    snapshot = json.loads(capsys.readouterr().out)
    assert snapshot["issues"][0]["metric"] == "capital_expenditure"
    fcf, margin = snapshot["cash_flow"]
    assert fcf["inputs"][0]["metric"] == "operating_cash_flow"
    assert fcf["inputs"][0]["value"] == "118254000000"
    assert all(r["value"] is None and r["reason"] for r in (fcf, margin))


def test_snapshot_health_reuses_one_sec_response(snapshot_api, capsys):
    api, calls, overrides = snapshot_api
    payload = json.loads((FIXTURES / "sec-apple-company-facts.json").read_bytes())
    balances = json.loads((FIXTURES / "sec-apple-balance-sheet.json").read_bytes())
    payload["facts"]["us-gaap"].update(balances["facts"]["us-gaap"])
    path = "/api/xbrl/companyfacts/CIK0000320193.json"
    overrides[path] = httpx.Response(200, json=payload)

    snapshot = api.get("/api/v1/companies/snapshot", params={"query": "AAPL"}).json()
    assert calls.count(path) == 1
    assert cli.main(["AAPL"]) == 0
    results = snapshot["financial_health"]
    assert results == json.loads(capsys.readouterr().out)["financial_health"]
    assert all(r["value"] is None and "ShortTermBorrowings" in r["reason"] for r in results[:3])
    ratio = results[3]
    assert ratio["metric"] == "current_ratio"
    assert Decimal(ratio["value"]) == Decimal(152987) / 176392
    assert ratio["period_end"] == "2024-09-28"
    for fact, tag in zip(ratio["inputs"], ["AssetsCurrent", "LiabilitiesCurrent"], strict=True):
        assert fact["report_date"] == ratio["period_end"]
        assert fact["evidence"]["accession_number"] == "0000320193-24-000123"
        assert fact["evidence"]["locator"].endswith(f"us-gaap:{tag}")
