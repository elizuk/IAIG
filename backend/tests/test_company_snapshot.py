import json
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from unittest.mock import Mock

import httpx
import pytest
from fastapi.testclient import TestClient

from app import cli
from app.main import app
from app.models.schemas import AnalysisContext, Evidence, FundamentalAnalysis
from app.services.claim_verification import metric_lookup, verify_claims
from app.services.company_snapshot import freshness_issues
from app.services.financial_calculator import calculate_annual_pe
from app.services.company_catalog import CompanyCatalog
from app.services.company_snapshot import CompanySnapshotService, get_company_snapshot_service
from app.tools.market_data import MarketDataClient, MarketDataUnavailable, MarketPoint, MarketSeries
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
        if path == "/stocks/v1/splits":
            assert dict(request.url.params) == {
                "ticker": "AAPL",
                "execution_date.gte": "2024-09-28",
                "execution_date.lte": "2024-11-05"
                if "/v2/aggs/ticker/AAPL/prev" in overrides
                else "2026-12-09",
            }
            return overrides[path]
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
    assert {i["category"] for i in by_name["issues"]} == {"stale"}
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
    if code == "unsupported_instrument":
        assert snapshot["issues"][0]["category"] == "unsupported"
    assert calls == [
        "/files/company_tickers_exchange.json",
        "/submissions/CIK0000320193.json",
        APPLE_FILING,
    ]


def test_snapshot_reuses_the_selected_filing_document(snapshot_api):
    _, calls, overrides = snapshot_api
    cover = (FIXTURES / "sec-apple-cover.html").read_text()
    html = (
        cover + "<div>Item 1. Business</div><p>Example narrative.</p><div>Item 2. Properties</div>"
    )
    overrides[APPLE_FILING] = httpx.Response(200, text=html)
    snapshot, document = cli.get_company_snapshot_service().gather_with_document("AAPL")
    assert calls.count(APPLE_FILING) == 1
    assert document.html == html and "Example narrative" not in snapshot.model_dump_json()
    assert document.filing.cik == snapshot.company.cik
    fact = snapshot.financial_facts[0]
    assert document.filing.accession_number == fact.evidence.accession_number
    assert document.filing.report_date == fact.period_end


@pytest.mark.parametrize(
    "status,code", [(403, "filing_unavailable"), (200, "unconfirmed_instrument")]
)
def test_unusable_cover_withholds_document(snapshot_api, status, code):
    _, _, overrides = snapshot_api
    overrides[APPLE_FILING] = httpx.Response(status, text="<html>Unavailable")
    snapshot, document = cli.get_company_snapshot_service().gather_with_document("AAPL")
    assert document is None and snapshot.issues[0].code == code


def test_provider_failure_preserves_facts_and_cli_returns_partial_json(snapshot_api, capsys):
    _, _, overrides = snapshot_api
    overrides["/v2/aggs/ticker/AAPL/prev"] = httpx.Response(429)
    assert cli.main(["AAPL"]) == 1
    snapshot = json.loads(capsys.readouterr().out)
    assert snapshot["closing_price"] is None
    assert len(snapshot["financial_facts"]) == 5
    assert snapshot["cash_flow"][0]["value"] == "108807000000"
    assert snapshot["issues"][0]["code"] == "rate_limited"
    assert snapshot["issues"][0]["category"] == "missing"
    assert snapshot["performance"][0]["status"] == "available"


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
    assert snapshot["performance"] == [] and snapshot["historical_facts"] == {}
    assert snapshot["annual_pe"]["price"] == snapshot["closing_price"]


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


@pytest.fixture
def valuation(snapshot_api):
    _, _, overrides = snapshot_api
    facts = json.loads((FIXTURES / "sec-apple-company-facts.json").read_bytes())
    concepts = facts["facts"]["us-gaap"]
    row = concepts["RevenueFromContractWithCustomerExcludingAssessedTax"]["units"]["USD"][0]

    def prepare(values=(6.08,), unit="USD/shares"):
        concepts["EarningsPerShareDiluted"] = {
            "units": {unit: [dict(row, val=value) for value in values]}
        }
        overrides["/api/xbrl/companyfacts/CIK0000320193.json"] = httpx.Response(200, json=facts)

    prepare()
    overrides["/stocks/v1/splits"] = httpx.Response(200, json={"status": "OK", "results": []})
    return prepare


@pytest.fixture
def history(monkeypatch, valuation):
    start, end = date(2025, 11, 5), date(2026, 12, 9)
    days = (start + timedelta(days=i) for i in range(400))
    series = MarketSeries(
        ticker="AAPL",
        start=start,
        end=end,
        adjusted=True,
        points=[
            MarketPoint(session_date=d, close=Decimal("352.27")) for d in days if d.weekday() < 5
        ],
        evidence=Evidence(source="Massive", url="https://example.com/history", locator="results"),
    )
    get_series = Mock(return_value=series)
    monkeypatch.setattr(MarketDataClient, "get_series", get_series)
    return get_series


def test_market_history_cli(history, capsys):
    assert cli.main(["AAPL"]) == 0
    default = json.loads(capsys.readouterr().out)
    assert default["market_indicators"] == []
    history.assert_not_called()
    assert cli.main(["Apple Inc.", "--market-history"]) == 0
    data = json.loads(capsys.readouterr().out)
    history.assert_called_once_with("AAPL", date(2025, 11, 5), date(2026, 12, 9))
    assert data["annual_pe"]["status"] == "available"
    assert data["annual_pe"] == default["annual_pe"]
    assert data["closing_price"] == default["closing_price"]
    assert len(data["market_indicators"]) == 6
    for result in data["market_indicators"]:
        assert result["status"] == "available" and Decimal(result["value"]) == 0
        assert result["period_start"] and result["period_end"] == "2026-12-09"
        assert result["formula"] and result["observations"] >= 2
        assert result["evidence"] == history.return_value.evidence.model_dump(mode="json")
    assert "points" not in json.dumps(data)


@pytest.mark.parametrize("mode", ["--plain", "--fundamental", "--fundamental-rag"])
def test_market_history_is_snapshot_only(mode):
    with pytest.raises(SystemExit) as exc:
        cli.main(["AAPL", "--market-history", mode])
    assert exc.value.code == 2


@pytest.mark.parametrize(
    "path,code",
    [(APPLE_FILING, "filing_unavailable"), ("/v2/aggs/ticker/AAPL/prev", "access_denied")],
)
def test_history_requires_verified_instrument_and_price(snapshot_api, history, path, code):
    snapshot_api[2][path] = httpx.Response(403)
    snapshot = cli.get_company_snapshot_service().gather("AAPL", include_market_history=True)
    history.assert_not_called()
    assert snapshot.market_indicators == []
    assert [i.code for i in snapshot.issues if i.category != "stale"] == [code]


def test_short_history_without_company_facts(snapshot_api, history):
    snapshot_api[2]["/api/xbrl/companyfacts/CIK0000320193.json"] = httpx.Response(403)
    series = history.return_value
    series.points = series.points[-30:]
    snapshot, document = cli.get_company_snapshot_service().gather_with_document(
        "AAPL", include_market_history=True
    )
    assert document and snapshot.annual_pe.value is None
    assert [i.code for i in snapshot.issues if i.category != "stale"] == [
        "company_facts_unavailable"
    ]
    assert len(snapshot.market_indicators) == 6
    for result in snapshot.market_indicators:
        assert result.evidence is series.evidence
        if result.metric == "price_return_1m":
            assert result.value == 0
        else:
            assert result.status == "unavailable" and result.reason


@pytest.mark.parametrize(
    "case,code",
    [
        ("empty", "no_market_history"),
        ("failure", "rate_limited"),
        ("ticker", "conflicting_market_history"),
        ("session", "conflicting_market_history"),
        ("price", "conflicting_market_history"),
    ],
)
def test_history_issue_preserves_financial_snapshot(history, case, code):
    service = cli.get_company_snapshot_service()
    original = service.gather("AAPL")
    series = history.return_value
    if case == "empty":
        history.return_value = None
    elif case == "failure":
        history.side_effect = MarketDataUnavailable(code, "Massive rate limit was reached.")
    elif case == "ticker":
        series.ticker = "OTHER"
    elif case == "session":
        series.points.pop()
    else:
        series.points[-1].close += Decimal("0.0001")
    snapshot = service.gather("AAPL", include_market_history=True)
    history.assert_called_once()
    assert snapshot.market_indicators == []
    assert snapshot.closing_price == original.closing_price
    assert snapshot.financial_facts == original.financial_facts
    assert snapshot.indicators() == original.indicators()
    assert snapshot.annual_pe.status == "available"
    issue = snapshot.issues[-1]
    assert issue.component == "market" and issue.code == code
    assert issue.category == ("conflicting" if code == "conflicting_market_history" else "missing")
    if case == "failure":
        assert "rate limit" in issue.message


def test_annual_pe_claim_needs_eps_and_price(valuation):
    context = cli.get_company_snapshot_service().gather("AAPL")
    pe = context.annual_pe
    eps = pe.inputs[0].evidence.evidence_id
    price = pe.price.evidence.evidence_id
    metrics = metric_lookup(context)
    ref = next(k for k, v in metrics.items() if v is pe)
    analysis = FundamentalAnalysis(summary="Valuation.", selected_metrics=[ref], claims=[])
    (fact,), limitations = verify_claims(metrics, analysis)
    assert not limitations
    assert fact.verification == "verified" and fact.result is pe
    assert fact.evidence_ids == [eps, price, pe.split_check.evidence.evidence_id]
    evidence = pe.price.evidence
    pe.price.evidence = None
    assert verify_claims(metrics, analysis)[0][0].verification == "unverified"
    pe.price.evidence = evidence
    pe.inputs = []
    assert verify_claims(metrics, analysis)[0][0].verification == "unverified"


def test_annual_pe_cli(valuation, capsys):
    valuation([6.08, 6.08])
    assert cli.main(["AAPL"]) == 0
    data = json.loads(capsys.readouterr().out)
    pe = data["annual_pe"]
    assert pe["status"] == "available" and pe["unit"] == "ratio"
    assert Decimal(pe["value"]) == Decimal("352.27") / Decimal("6.08")
    assert pe["price"] == data["closing_price"]
    assert pe["split_check"]["unchanged"]
    assert "stocks/v1/splits" in pe["split_check"]["evidence"]["url"]
    (eps,) = pe["inputs"]
    assert eps["unit"] == "USD/shares"
    assert eps["period_start"] == pe["period_start"] == "2023-10-01"
    assert eps["period_end"] == pe["period_end"] == "2024-09-28"
    assert eps["evidence"]["url"].endswith(APPLE_FILING)
    assert "Item 8" in eps["evidence"]["locator"]
    assert "EarningsPerShareDiluted" in eps["evidence"]["locator"]


@pytest.mark.parametrize(
    ("values", "unit", "reason"),
    [
        ([], "USD/shares", "Missing"),
        ([0], "USD/shares", "positive"),
        ([-1], "USD/shares", "positive"),
        ([6, 7], "USD/shares", "Conflicting"),
        ([6], "EUR/shares", "USD/shares"),
    ],
)
def test_unusable_eps(snapshot_api, valuation, values, unit, reason):
    valuation(values, unit)
    snapshot = cli.get_company_snapshot_service().gather("AAPL")
    assert snapshot.annual_pe.value is None and reason in snapshot.annual_pe.reason
    assert len(snapshot.financial_facts) == 5 and snapshot.cash_flow[0].status == "available"
    assert "/stocks/v1/splits" not in snapshot_api[1]


@pytest.mark.parametrize(
    "body", [{"results": [{"ticker": "AAPL"}]}, {}, {"results": [], "next_url": "more"}, None]
)
def test_split_uncertainty(snapshot_api, valuation, body):
    snapshot_api[2]["/stocks/v1/splits"] = (
        httpx.Response(403) if body is None else httpx.Response(200, json={"status": "OK", **body})
    )
    result = cli.get_company_snapshot_service().gather("AAPL").annual_pe
    assert result.value is None and "split" in result.reason.lower()
    assert result.inputs and result.price


@pytest.mark.parametrize("extra", ["Class A", "second"])
def test_share_classes(snapshot_api, valuation, extra):
    cover = (FIXTURES / "sec-apple-cover.html").read_text()
    if extra == "second":
        cover += cover.replace("c-2", "other").replace("AAPL", "OTHER")
    else:
        cover = cover.replace("Common Stock", "Class A Common Stock")
    snapshot_api[2][APPLE_FILING] = httpx.Response(200, text=cover)
    result = cli.get_company_snapshot_service().gather("AAPL").annual_pe
    assert result.value is None and "class" in result.reason


def test_price_compatibility(valuation):
    snapshot = cli.get_company_snapshot_service().gather("AAPL")
    (eps,) = snapshot.annual_pe.inputs
    splits = snapshot.annual_pe.split_check
    price = snapshot.closing_price
    assert (
        calculate_annual_pe(snapshot, eps, splits.model_copy(update={"ticker": "OTHER"})).value
        is None
    )
    for changes, reason in [
        ({"currency": "EUR"}, "currency"),
        ({"ticker": "OTHER"}, "identity"),
        ({"adjusted": None}, "Unadjusted"),
        ({"adjusted": True}, "Unadjusted"),
        ({"session_date": eps.period_end}, "price date"),
        ({"evidence": None}, "evidence"),
        ({}, "Missing closing price"),
    ]:
        snapshot.closing_price = price.model_copy(update=changes) if changes else None
        result = calculate_annual_pe(snapshot, eps, splits)
        assert result.value is None and reason in result.reason


def test_freshness_boundaries():
    end = date(2024, 11, 30)
    close = date(2026, 2, 21)
    assert not freshness_issues(date(2026, 2, 28), end, close)
    issues = freshness_issues(date(2026, 3, 1), end, close)
    assert [(i.category, i.period_end) for i in issues] == [("stale", close), ("stale", end)]


def test_analysis_context(snapshot_api, valuation, monkeypatch, capsys):
    _, calls, overrides = snapshot_api
    # Synthetic prior years and debt complement the recorded annual extract.
    path = "/api/xbrl/companyfacts/CIK0000320193.json"
    payload = overrides[path].json()
    concepts = payload["facts"]["us-gaap"]
    submissions = json.loads((FIXTURES / "sec-apple-submissions.json").read_bytes())
    columns = submissions["filings"]["recent"]
    for year, start, end in [
        (2023, "2022-09-25", "2023-09-30"),
        (2022, "2021-09-26", "2022-09-24"),
    ]:
        accession = f"0000320193-{year % 100}-000001"
        filed = f"{year}-11-01"
        columns["form"].append("10-K")
        columns["accessionNumber"].append(accession)
        columns["filingDate"].append(filed)
        columns["reportDate"].append(end)
        columns["primaryDocument"].append(f"apple{year}.htm")
        for concept in concepts.values():
            if "USD" in concept["units"]:
                concept["units"]["USD"].append(
                    dict(
                        start=start,
                        end=end,
                        fy=year,
                        fp="FY",
                        form="10-K",
                        filed=filed,
                        accn=accession,
                        val=100 * (year - 2021),
                    )
                )
    balances = json.loads((FIXTURES / "sec-apple-balance-sheet.json").read_bytes())
    concepts.update(balances["facts"]["us-gaap"])
    concepts["ShortTermBorrowings"] = concepts["CommercialPaper"]
    overrides[path] = httpx.Response(200, json=payload)
    overrides["/submissions/CIK0000320193.json"] = httpx.Response(200, json=submissions)

    # Use a recent session relative to the fixture filing.
    class Clock(datetime):
        @classmethod
        def now(cls, tz):
            return datetime(2024, 11, 6, tzinfo=UTC)

    monkeypatch.setattr("app.services.company_snapshot.datetime", Clock)
    bar = json.loads((FIXTURES / "massive-aapl-prev.json").read_bytes())
    bar["results"][0]["t"] = 1730782800000
    overrides["/v2/aggs/ticker/AAPL/prev"] = httpx.Response(200, json=bar)
    assert cli.main(["AAPL"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert not data["issues"]
    assert len(calls) == len(set(calls)) == len(PATHS) + 1
    assert list(data["historical_facts"]) == ["2023-09-30", "2022-09-24"]
    results = data["performance"]
    assert len(results) == 12
    assert all(
        r["status"] == "available" for r in results + data["financial_health"] + data["cash_flow"]
    )
    assert results[0]["metric"] == "net_profit_margin"
    assert Decimal(results[0]["value"]) == Decimal(93736) / 391035 * 100
    assert results[7]["metric"] == "revenue_growth_yoy" and Decimal(results[7]["value"]) == 100
    revenue = data["financial_facts"][0]["evidence"]["evidence_id"]
    assert revenue == next(
        f["evidence"]["evidence_id"] for f in results[0]["inputs"] if f["metric"] == "revenue"
    )
    assert revenue != data["historical_facts"]["2023-09-30"][0]["evidence"]["evidence_id"]
    pe = data["annual_pe"]
    assert pe["price"] == data["closing_price"] and pe["split_check"]["evidence"]["evidence_id"]
    assert AnalysisContext.model_validate(data).model_dump(mode="json") == data

    columns["accessionNumber"][1] = "0000320193-23-000002"
    columns["reportDate"][1] = columns["reportDate"][0]
    overrides["/submissions/CIK0000320193.json"] = httpx.Response(200, json=submissions)
    partial = cli.get_company_snapshot_service().gather("AAPL")
    assert partial.issues[0].category == "conflicting"
    assert partial.issues[0].period_end == date(2024, 9, 28)
    assert partial.issues[1].category == "unsupported"
    assert partial.annual_pe.value is None and partial.closing_price
    assert not partial.financial_facts and partial.historical_facts
