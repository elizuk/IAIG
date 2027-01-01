import json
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


START = date(2026, 12, 3)
END = date(2026, 12, 8)
# Friday midnight ET and Sunday 9 p.m. ET (Monday's session).
FRIDAY = int(datetime(2026, 12, 4, 5, tzinfo=UTC).timestamp() * 1000)
MONDAY = int(datetime(2026, 12, 7, 2, tzinfo=UTC).timestamp() * 1000)


@pytest.fixture
def history(monkeypatch):
    payload = {
        "status": "OK",
        "ticker": "AAPL",
        "adjusted": True,
        "resultsCount": 1,
        "results": [{"t": FRIDAY, "c": 100, "v": 0}],
    }

    def respond(request):
        return httpx.Response(200, text=json.dumps(payload))

    with httpx.Client(transport=httpx.MockTransport(respond)) as http:
        monkeypatch.setattr(httpx, "get", http.get)
        yield payload


def test_series_request_and_session_transition(monkeypatch):
    def respond(request):
        assert request.url.path == "/v2/aggs/ticker/BRK.B/range/1/day/2026-12-03/2026-12-08"
        assert dict(request.url.params) == {"adjusted": "true", "sort": "asc", "limit": "5000"}
        assert request.headers["Authorization"] == "Bearer fixture-key"
        return httpx.Response(
            200,
            text=(
                '{"status":"OK","ticker":"BRK.B","adjusted":true,"resultsCount":2,"results":['
                f'{{"t":{FRIDAY},"c":337.330000000000001,"v":26294549.514835001}},'
                f'{{"t":{MONDAY},"c":340}}]}}'
            ),
        )

    with httpx.Client(transport=httpx.MockTransport(respond)) as http:
        monkeypatch.setattr(httpx, "get", http.get)
        series = MarketDataClient("fixture-key").get_series(" brk-b ", START, END)

    assert (series.ticker, series.start, series.end) == ("BRK-B", START, END)
    assert series.adjusted is True
    assert series.currency == "USD"
    assert series.source == series.evidence.source == "Massive"
    assert series.evidence.locator == "results"
    assert str(series.evidence.url) == (
        "https://api.massive.com/v2/aggs/ticker/BRK.B/range/1/day/2026-12-03/2026-12-08"
        "?adjusted=true&sort=asc&limit=5000"
    )
    friday, monday = series.points
    assert friday.session_date == date(2026, 12, 4)
    assert friday.close == Decimal("337.330000000000001")
    assert friday.volume == Decimal("26294549.514835001")
    assert monday.session_date == date(2026, 12, 7)
    assert monday.close == Decimal("340")
    assert monday.volume is None


def test_series_single_day_with_zero_volume(history):
    day = date(2026, 12, 4)
    series = MarketDataClient("fixture-key").get_series("AAPL", day, day)
    assert series.points[0].volume == Decimal(0)


@pytest.mark.parametrize("omit_results", [False, True])
def test_empty_series(history, omit_results):
    history.update(resultsCount=0, results=[])
    if omit_results:
        del history["results"]
    assert MarketDataClient("fixture-key").get_series("AAPL", START, END) is None


def assert_invalid_series():
    with pytest.raises(MarketDataUnavailable) as error:
        MarketDataClient("fixture-key").get_series("AAPL", START, END)
    assert error.value.code == "invalid_response"


@pytest.mark.parametrize(
    "changes",
    [
        {"status": "ERROR"},
        {"ticker": "MSFT"},
        {"adjusted": False},
        {"adjusted": 1},
        {"resultsCount": 2},
        {"resultsCount": True},
        {"results": {}},
        {"results": [None]},
        {"results": [{"t": FRIDAY}]},
        {"next_url": "more"},
    ],
)
def test_invalid_series_response(history, changes):
    history.update(changes)
    assert_invalid_series()


@pytest.mark.parametrize("field", ["ticker", "adjusted", "resultsCount", "results"])
def test_missing_series_field(history, field):
    del history[field]
    assert_invalid_series()


@pytest.mark.parametrize(
    "timestamps",
    [
        [FRIDAY, FRIDAY],
        [MONDAY, FRIDAY],
        [FRIDAY - 2 * 86400000],
        [MONDAY + 2 * 86400000],
        [True],
    ],
)
def test_invalid_series_dates(history, timestamps):
    history.update(resultsCount=len(timestamps), results=[{"t": t, "c": 1} for t in timestamps])
    assert_invalid_series()


@pytest.mark.parametrize("field", ["c", "v"])
@pytest.mark.parametrize("value", [-1, True, "100", None, float("nan"), float("inf")])
def test_invalid_series_number(history, field, value):
    history["results"][0][field] = value
    assert_invalid_series()


def test_zero_series_close(history):
    history["results"][0]["c"] = 0
    assert_invalid_series()


def test_series_preflight(monkeypatch):
    def unexpected_request(*args, **kwargs):
        pytest.fail("Preflight failure must not contact Massive")

    monkeypatch.setattr(httpx, "get", unexpected_request)
    with pytest.raises(ValueError):
        MarketDataClient("fixture-key").get_series("AAPL", END, START)
    with pytest.raises(MarketDataUnavailable) as error:
        MarketDataClient("").get_series("AAPL", START, END)
    assert error.value.code == "missing_api_key"


@pytest.mark.parametrize(("status", "code"), [(401, "invalid_api_key"), (403, "access_denied")])
def test_series_provider_failure(monkeypatch, status, code):
    with httpx.Client(
        transport=httpx.MockTransport(lambda request: httpx.Response(status))
    ) as http:
        monkeypatch.setattr(httpx, "get", http.get)
        with pytest.raises(MarketDataUnavailable) as error:
            MarketDataClient("fixture-key").get_series("AAPL", START, END)
    assert error.value.code == code
