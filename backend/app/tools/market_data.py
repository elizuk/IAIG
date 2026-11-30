"""Market-data interface.

No vendor is selected. The API key, when one is configured, stays on the
client and is not sent anywhere yet.
"""

from pydantic import BaseModel, Field

from app.config import get_settings


class MarketSeries(BaseModel):
    subject: str
    points: list[dict[str, str]] = Field(default_factory=list)


class MarketDataClient:
    """Placeholder client for prices and related series."""

    def __init__(self, api_key: str | None = None) -> None:
        self._api_key = api_key if api_key is not None else get_settings().market_data_api_key

    def get_series(self, subject: str) -> MarketSeries:
        raise NotImplementedError("Market data retrieval is not implemented yet.")
