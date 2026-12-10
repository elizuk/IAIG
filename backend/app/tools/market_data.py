"""Market-data client for Massive."""

from datetime import date, datetime
from decimal import Decimal
from urllib.parse import quote
from zoneinfo import ZoneInfo

import httpx
from pydantic import BaseModel, Field

from app.config import get_settings


class MarketDataUnavailable(RuntimeError):
    """The provider could not supply a valid market-data response."""


class ClosingPrice(BaseModel):
    """One instrument's closing price, with currency, session date, and provider."""

    ticker: str
    close: Decimal
    currency: str
    session_date: date
    source: str


class MarketSeries(BaseModel):
    """Placeholder for historical prices across multiple sessions."""

    subject: str
    points: list[dict[str, str]] = Field(default_factory=list)


class MarketDataClient:
    """Fetch stock prices using the configured Massive API key."""

    def __init__(self, api_key: str | None = None) -> None:
        self._api_key = api_key if api_key is not None else get_settings().market_data_api_key

    def get_previous_close(self, ticker: str) -> ClosingPrice | None:
        """Fetch the previous session's close. Return None if the provider has no data."""
        symbol = ticker.strip().upper()
        if not self._api_key:
            raise MarketDataUnavailable("Massive API key is missing.")

        ticker_path = quote(symbol, safe="")
        url = f"https://api.massive.com/v2/aggs/ticker/{ticker_path}/prev"
        try:
            response = httpx.get(
                url,
                headers={"Authorization": f"Bearer {self._api_key}"},
                # Request the price observed in that session without split adjustments.
                params={"adjusted": "false"},
                timeout=10.0,
            )
            response.raise_for_status()
        except httpx.HTTPError as exc:
            raise MarketDataUnavailable("Could not fetch the Massive closing price.") from exc

        try:
            # Preserve the JSON decimal value without an intermediate binary float.
            payload = response.json(parse_float=Decimal)
            if not isinstance(payload, dict) or payload.get("status") != "OK":
                raise ValueError("Massive did not return a successful result.")

            bars = payload.get("results")
            # An empty successful response is distinct from a malformed payload.
            if bars == [] or (bars is None and payload.get("resultsCount") == 0):
                return None
            if not isinstance(bars, list) or len(bars) != 1:
                raise ValueError("Expected one daily bar from Massive.")

            bar = bars[0]
            # The session date follows the New York stock-market clock.
            session_date = datetime.fromtimestamp(
                bar["t"] / 1000, tz=ZoneInfo("America/New_York")
            ).date()
            return ClosingPrice(
                ticker=symbol,
                close=bar["c"],
                currency="USD",
                session_date=session_date,
                source="Massive",
            )
        except (KeyError, TypeError, ValueError, OverflowError, OSError) as exc:
            raise MarketDataUnavailable("Massive returned invalid closing price data.") from exc

    def get_series(self, subject: str) -> MarketSeries:
        """Planned entry point for requesting multiple sessions of market data."""
        raise NotImplementedError("Market data retrieval is not implemented yet.")
