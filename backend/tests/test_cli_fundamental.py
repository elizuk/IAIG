"""CLI fundamental analysis uses a gathered snapshot. Completions are mocked."""

import json
from datetime import UTC, datetime

from app import cli
from app.models.schemas import (
    AnalysisContext,
    CompanyIdentity,
    CompanyListing,
    FundamentalFinding,
)


def _context() -> AnalysisContext:
    identity = CompanyIdentity(cik="0000320193", name="Apple Inc.")
    return AnalysisContext(
        gathered_at=datetime(2026, 12, 11, tzinfo=UTC),
        company=identity,
        listing=CompanyListing(
            name="Apple Inc.",
            ticker="AAPL",
            exchange="Nasdaq",
            cik=identity.cik,
        ),
    )


def test_cli_fundamental_prints_the_finding(monkeypatch, capsys):
    snapshot = _context()
    monkeypatch.setattr(
        cli,
        "get_company_snapshot_service",
        lambda: type("Service", (), {"gather": staticmethod(lambda query: snapshot)})(),
    )
    monkeypatch.setattr(
        cli.FundamentalAgent,
        "run",
        lambda self, request: FundamentalFinding(
            subject=request.subject,
            summary="Revenue is available.",
            status="complete",
        ),
    )

    assert cli.main(["AAPL", "--fundamental"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["context"]["listing"]["ticker"] == "AAPL"
    assert payload["fundamental"]["summary"] == "Revenue is available."
    assert payload["fundamental"]["agent"] == "fundamental"


def test_cli_fundamental_requires_a_configured_provider(monkeypatch, capsys):
    snapshot = _context()
    monkeypatch.setattr(
        cli,
        "get_company_snapshot_service",
        lambda: type("Service", (), {"gather": staticmethod(lambda query: snapshot)})(),
    )
    monkeypatch.setenv("LLM_PROVIDER", "")
    monkeypatch.setenv("LLM_API_KEY", "")
    from app.config import get_settings

    get_settings.cache_clear()

    assert cli.main(["AAPL", "--fundamental"]) == 1
    payload = json.loads(capsys.readouterr().out)
    assert payload["error"] == "llm_unconfigured"
    get_settings.cache_clear()


def test_cli_fundamental_exits_one_for_a_partial_finding(monkeypatch, capsys):
    snapshot = _context()
    monkeypatch.setattr(
        cli,
        "get_company_snapshot_service",
        lambda: type("Service", (), {"gather": staticmethod(lambda query: snapshot)})(),
    )
    monkeypatch.setattr(
        cli.FundamentalAgent,
        "run",
        lambda self, request: FundamentalFinding(
            subject=request.subject,
            summary="Net income is missing.",
            status="partial",
        ),
    )

    assert cli.main(["AAPL", "--fundamental"]) == 1
    payload = json.loads(capsys.readouterr().out)
    assert payload["fundamental"]["status"] == "partial"
