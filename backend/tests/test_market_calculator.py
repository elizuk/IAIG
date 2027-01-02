from datetime import date, timedelta
from decimal import Decimal

import pytest

from app.models.schemas import Evidence
from app.services.market_calculator import calculate_market_indicators
from app.tools.market_data import MarketPoint, MarketSeries

END = date(2025, 1, 6)
ANCHOR = date(2024, 1, 5)
WEEK_START = date(2024, 1, 8)
DAY = timedelta(days=1)
EVIDENCE = Evidence(source="Massive", url="https://example.com/history", locator="results")


def calculate(prices):
    series = MarketSeries(
        ticker="AAPL",
        start=min(prices, default=ANCHOR),
        end=max(prices, default=END) + DAY,
        adjusted=True,
        points=[MarketPoint(session_date=d, close=c) for d, c in sorted(prices.items())],
        evidence=EVIDENCE,
    )
    results = calculate_market_indicators(series)
    assert len(results) == 6
    for result in results:
        assert result.unit == "%" and result.formula
        assert result.evidence is series.evidence
        assert result.period_end == max(prices, default=None)
        if result.value is None:
            assert result.status == "unavailable" and result.reason
        else:
            assert result.status == "available" and result.reason is None
    return {r.metric: r for r in results}


@pytest.fixture
def prices():
    days = (ANCHOR + i * DAY for i in range((END - ANCHOR).days + 1))
    return {d: 100 for d in days if d.weekday() < 5}


def test_endpoint_returns_and_weekend_fallback():
    month = date(2024, 12, 6)
    quarter = date(2024, 10, 4)  # October 6 was Sunday.
    results = calculate({ANCHOR: 100, quarter: 125, month: 80, END: 100})
    for metric, start, expected in (
        ("price_return_1m", month, 25),
        ("price_return_3m", quarter, -20),
        ("price_return_1y", ANCHOR, 0),
    ):
        result = results[metric]
        assert result.period_start == start and result.observations == 2
        assert result.value == expected
        assert result.formula == "(end_close / start_close - 1) * 100"
    assert results["max_drawdown_1y"].value is None


@pytest.mark.parametrize(
    "metric,start,end",
    [
        ("price_return_1m", date(2023, 2, 28), date(2023, 3, 31)),
        ("price_return_1m", date(2024, 4, 30), date(2024, 5, 31)),
        ("price_return_3m", date(2024, 2, 29), date(2024, 5, 31)),
        ("price_return_1y", date(2023, 2, 28), date(2024, 2, 29)),
    ],
)
def test_calendar_clamping(metric, start, end):
    result = calculate({start: 100, start + DAY: 200, end: 125})[metric]
    assert result.period_start == start and result.value == 25


@pytest.mark.parametrize("days,expected", [(7, 25), (8, None)])
def test_start_tolerance_and_partial_history(days, expected):
    target = date(2024, 12, 6)
    results = calculate({target - days * DAY: 80, target + 3 * DAY: 90, END: 100})
    assert results["price_return_1m"].value == expected
    assert all(r.value is None for k, r in results.items() if k != "price_return_1m")


def test_sample_volatility(prices):
    prices[END] = 110
    result = calculate(prices)["annualized_volatility_1y"]
    # One 10% return and 260 zeros give sample variance 0.1**2 / 261.
    assert result.observations == 262 and result.period_start == ANCHOR
    expected = 10 * (Decimal(252) / 261).sqrt()
    assert abs(result.value - expected) < Decimal("1e-24")
    assert "sample_stdev" in result.formula and "sqrt(252)" in result.formula


def test_constant_and_rising_prices(prices):
    assert all(r.value == 0 for r in calculate(prices).values())
    rising = calculate({day: i for i, day in enumerate(prices, 1)})
    assert rising["max_drawdown_1y"].value == rising["drawdown_from_52w_high"].value == 0


def test_drawdown_recovery_and_window_boundaries(prices):
    prices[ANCHOR - DAY] = 10000
    prices[ANCHOR] = 200  # Within the year, outside the 52-week high window.
    prices[WEEK_START] = 80
    prices[WEEK_START + DAY] = 125
    results = calculate(prices)
    worst = results["max_drawdown_1y"]
    current = results["drawdown_from_52w_high"]
    assert worst.value == -60 and worst.period_start == ANCHOR
    assert current.value == -20 and current.period_start == WEEK_START
    assert current.observations == 261
    del prices[ANCHOR - DAY]
    assert calculate(prices) == results


def test_coverage_at_52_week_boundary(prices):
    del prices[WEEK_START]
    prices[ANCHOR] = 500
    current = calculate(prices)["drawdown_from_52w_high"]
    assert current.value == 0 and current.period_start == WEEK_START + DAY
    del prices[ANCHOR]
    assert calculate(prices)["drawdown_from_52w_high"].value is None


@pytest.mark.parametrize("count", [239, 240, 241])
def test_minimum_closes_per_window(prices, count):
    for day in list(prices)[2::5][: len(prices) - count]:
        del prices[day]
    results = calculate(prices)
    for metric in ("annualized_volatility_1y", "max_drawdown_1y", "drawdown_from_52w_high"):
        result = results[metric]
        expected = count - (metric == "drawdown_from_52w_high")
        assert result.observations == expected
        assert result.value == (0 if expected >= 240 else None)


@pytest.mark.parametrize("gap", [7, 8])
def test_internal_gap_only_affects_window_metrics(prices, gap):
    monday = date(2024, 6, 3)
    results = calculate({d: c for d, c in prices.items() if not monday < d < monday + gap * DAY})
    assert results["price_return_1y"].value == 0
    for metric in ("annualized_volatility_1y", "max_drawdown_1y", "drawdown_from_52w_high"):
        assert results[metric].value == (0 if gap == 7 else None)


def test_empty_series():
    for result in calculate({}).values():
        assert result.value is None and result.observations == 0
        assert result.period_start is None
