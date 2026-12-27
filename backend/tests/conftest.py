import pytest


@pytest.fixture(autouse=True)
def skip_provider_retry_sleep(monkeypatch):
    """Keep retry tests fast without changing production backoff."""
    monkeypatch.setattr("app.tools.http.time.sleep", lambda _seconds: None)
