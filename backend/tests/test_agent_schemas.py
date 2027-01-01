"""Claim and analysis-request contracts. No provider calls."""

from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from app.models.schemas import (
    AgentFinding,
    AnalysisContext,
    AnalysisRequest,
    Claim,
    CompanyIdentity,
    CompanyListing,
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


def test_request_can_carry_the_shared_context():
    request = AnalysisRequest(subject="AAPL", context=_context())

    assert request.context is not None
    assert request.context.listing.ticker == "AAPL"
    assert AnalysisRequest(subject="AAPL").context is None


def test_fact_requires_an_evidence_id():
    with pytest.raises(ValidationError):
        Claim(statement="Revenue increased.", kind="fact")
    with pytest.raises(ValidationError):
        Claim(statement="Revenue increased.", kind="fact", evidence_ids=[], verification="verified")


def test_claim_rejects_a_malformed_evidence_id():
    with pytest.raises(ValidationError):
        Claim(statement="Revenue increased.", kind="fact", evidence_ids=["sec-10k"])


def test_finding_keeps_a_sourced_fact_and_an_interpretation():
    evidence_id = "ev_" + "a" * 16
    finding = AgentFinding(
        agent="fundamental",
        subject="AAPL",
        summary="Revenue grew.",
        claims=[
            Claim(statement="Revenue increased.", kind="fact", evidence_ids=[evidence_id]),
            Claim(statement="Growth may slow.", kind="interpretation"),
        ],
    )

    assert finding.claims[0].evidence_ids == [evidence_id]
    assert finding.claims[1].kind == "interpretation"
    assert finding.claims[1].evidence_ids == []
