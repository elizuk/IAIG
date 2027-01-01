"""Logging must stay consistent and must not include secrets."""

import logging

from fastapi.testclient import TestClient

from app.config import get_settings
from app.database.connection import dispose_engine
from app.logging_config import configure_logging, presence
from app.main import app
from app.tools.market_data import MarketDataClient, MarketDataUnavailable


def test_presence_hides_the_secret_value():
    assert presence("secret-key") == "configured"
    assert presence("  ") == "missing"


def test_startup_log_omits_api_keys(tmp_path, monkeypatch, caplog):
    monkeypatch.setenv("DATABASE_PATH", str(tmp_path / "investments.db"))
    monkeypatch.setenv("MARKET_DATA_API_KEY", "super-secret-market-key")
    monkeypatch.setenv("LLM_API_KEY", "super-secret-llm-key")
    monkeypatch.setenv("LOG_LEVEL", "INFO")
    get_settings.cache_clear()
    dispose_engine()
    configure_logging("INFO")

    with caplog.at_level(logging.INFO, logger="app.main"):
        with TestClient(app):
            pass

    assert "Backend started" in caplog.text
    assert "market_data=configured" in caplog.text
    assert "super-secret-market-key" not in caplog.text
    assert "super-secret-llm-key" not in caplog.text
    dispose_engine()
    get_settings.cache_clear()


def test_market_failure_log_omits_the_api_key(caplog):
    client = MarketDataClient(api_key="")

    with caplog.at_level(logging.WARNING, logger="app.tools.market_data"):
        try:
            client.get_previous_close("AAPL")
        except MarketDataUnavailable:
            pass

    assert "Massive request failed code=missing_api_key" in caplog.text
    assert "Bearer" not in caplog.text
