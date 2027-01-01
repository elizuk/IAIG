"""Percentage indicators from one validated series of split-adjusted closes."""

from bisect import bisect_right
from calendar import monthrange
from datetime import date, timedelta
from decimal import Context, Decimal, DecimalException, localcontext
from itertools import pairwise
from statistics import stdev
from typing import Literal

from pydantic import BaseModel, Field

from app.models.schemas import Evidence
from app.tools.market_data import MarketPoint, MarketSeries

MarketMetric = Literal[
    "price_return_1m",
    "price_return_3m",
    "price_return_1y",
    "annualized_volatility_1y",
    "max_drawdown_1y",
    "drawdown_from_52w_high",
]


class MarketIndicator(BaseModel):
    metric: MarketMetric
    value: Decimal | None = Field(allow_inf_nan=False)
    unit: Literal["%"] = "%"
    period_start: date | None
    period_end: date | None
    observations: int
    formula: str
    evidence: Evidence
    status: Literal["available", "unavailable"]
    reason: str | None = None


def _months_before(end: date, months: int) -> date:
    year, month = divmod(end.year * 12 + end.month - 1 - months, 12)
    return date(year, month + 1, min(end.day, monthrange(year, month + 1)[1]))


def _window(
    points: list[MarketPoint], target: date, *, endpoints: bool = False, high: bool = False
) -> tuple[list[MarketPoint], str | None]:
    index = bisect_right(points, target, key=lambda p: p.session_date) - 1
    if index < 0 or (target - points[index].session_date).days > 7:
        return [], f"No closing price on or within seven days before {target}."
    if endpoints:
        return [points[index], points[-1]], None

    covered = points[index:]
    # A prior close can establish coverage without setting the 52-week high.
    window = covered[1:] if high and covered[0].session_date < target else covered
    if len(window) < 240:
        return window, "At least 240 closing prices are required."
    if any((b.session_date - a.session_date).days > 7 for a, b in pairwise(covered)):
        return window, "Gap between closing prices exceeds seven calendar days."
    return window, None


def _percentage(metric: MarketMetric, points: list[MarketPoint]) -> Decimal:
    closes = [p.close for p in points]
    if metric == "annualized_volatility_1y":
        returns = (b / a - 1 for a, b in pairwise(closes))
        return stdev(returns) * Decimal(252).sqrt() * 100
    if metric == "max_drawdown_1y":
        peak = closes[0]
        worst = Decimal(0)
        for close in closes:
            peak = max(peak, close)
            worst = min(worst, close / peak - 1)
        return worst * 100
    base = max(closes) if metric == "drawdown_from_52w_high" else closes[0]
    return (closes[-1] / base - 1) * 100


def calculate_market_indicators(series: MarketSeries) -> list[MarketIndicator]:
    """Count input closes, including both endpoints of each price return."""
    points = series.points
    end = points[-1].session_date if points else None
    results = []

    def add(
        metric: MarketMetric, formula: str, window: list[MarketPoint], reason: str | None
    ) -> None:
        value = None
        if reason is None:
            try:
                with localcontext(Context(prec=28)):
                    value = _percentage(metric, window)
            except DecimalException:
                reason = "Market calculation exceeds decimal arithmetic limits."
        results.append(
            MarketIndicator(
                metric=metric,
                value=value,
                period_start=window[0].session_date if window else None,
                period_end=end,
                observations=len(window),
                formula=formula,
                evidence=series.evidence,
                status="unavailable" if reason else "available",
                reason=reason,
            )
        )

    empty = ([], "No closing prices available.")
    for metric, months in (("price_return_1m", 1), ("price_return_3m", 3), ("price_return_1y", 12)):
        inputs = _window(points, _months_before(end, months), endpoints=True) if end else empty
        add(metric, "(end_close / start_close - 1) * 100", *inputs)

    year = _window(points, _months_before(end, 12)) if end else empty
    add(
        "annualized_volatility_1y",
        "sample_stdev(close[t] / close[t-1] - 1) * sqrt(252) * 100",
        *year,
    )
    add("max_drawdown_1y", "min(close / running_peak - 1) * 100", *year)
    weeks = _window(points, end - timedelta(weeks=52), high=True) if end else empty
    add("drawdown_from_52w_high", "(end_close / max_52w_close - 1) * 100", *weeks)
    return results
