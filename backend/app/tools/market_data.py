"""Market-data client for Massive."""

import logging
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Literal
from urllib.parse import quote
from zoneinfo import ZoneInfo

import httpx
from pydantic import BaseModel, Field

from app.config import get_settings
from app.models.schemas import ClosingPrice, Evidence, SplitCheck
from app.tools.http import get as provider_get

logger = logging.getLogger(__name__)


class MarketDataUnavailable(RuntimeError):
    """The provider could not supply a valid market-data response."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def _market_unavailable(code: str, message: str, exc: BaseException | None = None) -> None:
    logger.warning("Massive request failed code=%s", code)
    if exc is None:
        raise MarketDataUnavailable(code, message)
    raise MarketDataUnavailable(code, message) from exc


def _session_date(timestamp: int) -> date:
    """Derive the New York trade date from Massive's bar-start milliseconds."""
    if type(timestamp) is not int or timestamp <= 0:
        raise ValueError("Expected a positive Unix timestamp in milliseconds.")
    new_york = ZoneInfo("America/New_York")
    bar_start = datetime.fromtimestamp(timestamp / 1000, tz=new_york)
    session = bar_start.date()
    # From the December 7, 2026 session, a 9 p.m. start belongs to the next trade date.
    if session >= date(2026, 12, 6) and bar_start.hour == 21:
        session += timedelta(days=1)
    now = datetime.now(new_york)
    if (
        session < date(1990, 1, 1)
        or session.weekday() >= 5
        or session > now.date()
        or bar_start > now
    ):
        raise ValueError("Invalid date for a completed US stock session.")
    return session


def _symbols(ticker: str) -> tuple[str, str]:
    # SEC uses a dash for share classes that Massive represents with a dot.
    symbol = ticker.strip().upper()
    return symbol, symbol.replace("-", ".")


def _aggregate_payload(response: httpx.Response) -> dict:
    # Preserve the JSON decimal value without an intermediate binary float.
    payload = response.json(parse_float=Decimal)
    if not isinstance(payload, dict) or payload.get("status") != "OK":
        raise ValueError("Massive did not return a successful result.")
    return payload


class MarketPoint(BaseModel):
    session_date: date
    close: Decimal = Field(gt=0, allow_inf_nan=False)
    volume: Decimal | None = Field(default=None, ge=0, allow_inf_nan=False)


class MarketSeries(BaseModel):
    """Split-adjusted daily observations within the requested inclusive range."""

    ticker: str = Field(min_length=1)
    start: date
    end: date
    adjusted: Literal[True]
    currency: Literal["USD"] = "USD"
    source: Literal["Massive"] = "Massive"
    points: list[MarketPoint]
    evidence: Evidence


class MarketDataClient:
    """Fetch stock prices using the configured Massive API key."""

    def __init__(self, api_key: str | None = None) -> None:
        self._api_key = (
            api_key if api_key is not None else get_settings().market_data_api_key
        ).strip()

    def _get_aggregates(
        self, provider_symbol: str, path: str, params: dict[str, str]
    ) -> tuple[httpx.Response, str]:
        if not self._api_key:
            _market_unavailable("missing_api_key", "Massive API key is missing.")

        ticker_path = quote(provider_symbol, safe="")
        url = f"https://api.massive.com/v2/aggs/ticker/{ticker_path}/{path}"
        try:
            response = provider_get(
                url,
                headers={"Authorization": f"Bearer {self._api_key}"},
                params=params,
                timeout=10.0,
            )
            response.raise_for_status()
            return response, str(httpx.URL(url, params=params))
        except httpx.TimeoutException as exc:
            _market_unavailable("timeout", "Massive did not respond in time.", exc)
        except httpx.HTTPStatusError as exc:
            status = exc.response.status_code
            if status == 401:
                _market_unavailable("invalid_api_key", "Massive rejected the API key.", exc)
            if status == 403:
                _market_unavailable(
                    "access_denied", "Massive denied access. Check the API key and plan.", exc
                )
            if status == 429:
                _market_unavailable("rate_limited", "Massive rate limit was reached.", exc)
            _market_unavailable("provider_error", "Massive could not serve the price.", exc)
        except httpx.HTTPError as exc:
            _market_unavailable("connection_error", "Could not connect to Massive.", exc)

    def get_previous_close(self, ticker: str) -> ClosingPrice | None:
        """Return Massive's unadjusted daily close for the listing ticker.

        Return None for a valid empty response. Raise MarketDataUnavailable
        for missing credentials, request failures or malformed data.
        """
        symbol, provider_symbol = _symbols(ticker)
        response, url = self._get_aggregates(provider_symbol, "prev", {"adjusted": "false"})
        try:
            payload = _aggregate_payload(response)
            if ("ticker" in payload and payload["ticker"] != provider_symbol) or (
                "adjusted" in payload and payload["adjusted"] is not False
            ):
                raise ValueError("The Massive response does not match the request.")

            bars = payload.get("results")
            count = payload.get("resultsCount", len(bars) if isinstance(bars, list) else None)
            if type(count) is not int:
                raise ValueError("Invalid Massive result count.")
            # An empty successful response is distinct from a malformed payload.
            if count == 0 and (bars is None or bars == []):
                return None
            if count != 1 or not isinstance(bars, list) or len(bars) != 1:
                raise ValueError("Expected one daily bar from Massive.")

            bar = bars[0]
            if bar["T"] != provider_symbol or type(bar["c"]) not in (int, Decimal):
                raise ValueError("Invalid ticker or close in Massive daily bar.")
            return ClosingPrice(
                ticker=symbol,
                close=bar["c"],
                adjusted=payload.get("adjusted"),
                currency="USD",
                session_date=_session_date(bar["t"]),
                source="Massive",
                evidence=Evidence(source="Massive", url=url, locator="results[0].c"),
            )
        except (KeyError, TypeError, ValueError, InvalidOperation, OverflowError, OSError) as exc:
            _market_unavailable(
                "invalid_response", "Massive returned invalid closing price data.", exc
            )

    def check_splits(self, price: ClosingPrice, start: date) -> SplitCheck:
        """Only an explicit, complete empty result supports the unchanged share basis."""
        url = httpx.URL(
            "https://api.massive.com/stocks/v1/splits",
            params={
                "ticker": price.ticker.replace("-", "."),
                "execution_date.gte": start.isoformat(),
                "execution_date.lte": price.session_date.isoformat(),
            },
        )
        evidence = Evidence(source="Massive", url=str(url), locator="results")
        try:
            response = provider_get(
                str(url), headers={"Authorization": f"Bearer {self._api_key}"}, timeout=10.0
            )
            response.raise_for_status()
            body = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            _market_unavailable("splits_unavailable", "Could not verify split history.", exc)
        if (
            not isinstance(body, dict)
            or body.get("status") != "OK"
            or not isinstance(body.get("results"), list)
            or body.get("next_url")
        ):
            _market_unavailable("invalid_response", "Incomplete split history.")
        return SplitCheck(
            ticker=price.ticker,
            start=start,
            end=price.session_date,
            unchanged=not body["results"],
            evidence=evidence,
        )

    def get_series(self, ticker: str, start: date, end: date) -> MarketSeries | None:
        """Return one page of adjusted daily bars, or None for a valid empty range."""
        if start > end:
            raise ValueError("Market series start must be on or before end.")
        symbol, provider_symbol = _symbols(ticker)
        response, url = self._get_aggregates(
            provider_symbol,
            f"range/1/day/{start}/{end}",
            {"adjusted": "true", "sort": "asc", "limit": "5000"},
        )
        try:
            payload = _aggregate_payload(response)
            if (
                payload.get("ticker") != provider_symbol
                or payload.get("adjusted") is not True
                or payload.get("next_url")
            ):
                raise ValueError("Incomplete or mismatched Massive series.")
            bars = payload.get("results", [])
            count = payload["resultsCount"]
            if type(count) is not int or not isinstance(bars, list) or count != len(bars):
                raise ValueError("Invalid Massive result count.")
            if not bars:
                return None

            points: list[MarketPoint] = []
            for bar in bars:
                session = _session_date(bar["t"])
                if not start <= session <= end or (points and session <= points[-1].session_date):
                    raise ValueError("Invalid session range or order.")
                if type(bar["c"]) not in (int, Decimal) or (
                    "v" in bar and type(bar["v"]) not in (int, Decimal)
                ):
                    raise ValueError("Invalid close or volume type.")
                points.append(
                    MarketPoint(session_date=session, close=bar["c"], volume=bar.get("v"))
                )

            return MarketSeries(
                ticker=symbol,
                start=start,
                end=end,
                adjusted=True,
                points=points,
                evidence=Evidence(source="Massive", url=url, locator="results"),
            )
        except (KeyError, TypeError, ValueError, InvalidOperation, OverflowError, OSError) as exc:
            _market_unavailable("invalid_response", "Massive returned invalid daily bars.", exc)
