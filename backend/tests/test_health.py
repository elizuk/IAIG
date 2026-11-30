"""Health endpoint tests. No Docker services or API keys required."""

import pytest
from fastapi.testclient import TestClient

from app.config import get_settings
from app.database.connection import dispose_engine
from app.main import app


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_PATH", str(tmp_path / "investments.db"))
    monkeypatch.setenv("LLM_API_KEY", "")
    monkeypatch.setenv("LLM_PROVIDER", "")
    get_settings.cache_clear()
    dispose_engine()
    with TestClient(app) as test_client:
        yield test_client
    dispose_engine()
    get_settings.cache_clear()


def test_app_imports():
    assert app.title == "Investment Assistant"
    assert app.version == "0.1.0"


def test_health_returns_ok(client):
    response = client.get("/health")

    assert response.status_code == 200
    body = response.json()
    assert body == {"status": "ok"}
