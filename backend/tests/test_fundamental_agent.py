"""Fundamental agent uses the shared snapshot. Completions are mocked."""

from datetime import UTC, date, datetime
from decimal import Decimal

from pydantic import BaseModel, HttpUrl

from app.agents.fundamental_agent import FundamentalAgent
from app.models.schemas import (
    AnalysisContext,
    AnalysisRequest,
    Claim,
    CompanyIdentity,
    CompanyListing,
    DataIssue,
    Evidence,
    FinancialFact,
    FinancialIndicator,
    FundamentalAnalysis,
)
from app.services.llm_provider import ChatMessage


class _FakeProvider:
    def __init__(self, analysis: FundamentalAnalysis) -> None:
        self.analysis = analysis
        self.messages: list[ChatMessage] = []
        self.prompt_revision: str | None = None

    def complete(self, messages, *, model=None, prompt_revision=None):
        raise AssertionError("fundamental analysis uses structured output")

    def complete_structured(
        self,
        messages: list[ChatMessage],
        schema: type[BaseModel],
        *,
        model: str | None = None,
        prompt_revision: str | None = None,
    ):
        self.messages = messages
        self.prompt_revision = prompt_revision
        return self.analysis


def _evidence() -> Evidence:
    return Evidence(
        source="SEC",
        url=HttpUrl("https://www.sec.gov/example"),
        accession_number="0000320193-26-000001",
        filed_on=date(2026, 10, 31),
        locator="Item 8 revenue",
    )


def _context(*, issues: list[DataIssue] | None = None) -> AnalysisContext:
    identity = CompanyIdentity(cik="0000320193", name="Apple Inc.")
    evidence = _evidence()
    return AnalysisContext(
        gathered_at=datetime(2026, 12, 11, tzinfo=UTC),
        company=identity,
        listing=CompanyListing(
            name="Apple Inc.",
            ticker="AAPL",
            exchange="Nasdaq",
            cik=identity.cik,
        ),
        financial_facts=[
            FinancialFact(
                metric="revenue",
                value=Decimal("100"),
                unit="USD",
                period_start=date(2025, 9, 28),
                period_end=date(2026, 9, 26),
                fiscal_year=2026,
                fiscal_period="FY",
                evidence=evidence,
            )
        ],
        performance=[
            FinancialIndicator(
                metric="net_profit_margin",
                value=Decimal("20"),
                unit="%",
                period_start=date(2025, 9, 28),
                period_end=date(2026, 9, 26),
                formula="Net income * 100 / revenue",
                inputs=[],
                status="available",
            )
        ],
        issues=issues or [],
    )


def test_missing_context_does_not_call_the_model():
    provider = _FakeProvider(FundamentalAnalysis(summary="unused"))
    finding = FundamentalAgent(provider).run(AnalysisRequest(subject="AAPL"))

    assert finding.status == "insufficient_data"
    assert finding.claims == []
    assert provider.messages == []


def test_agent_sends_facts_indicators_and_issues_to_the_model():
    context = _context(
        issues=[
            DataIssue(
                component="financials",
                code="missing_fact",
                message="Net income is missing.",
                metric="net_income",
            )
        ]
    )
    evidence_id = context.financial_facts[0].evidence.evidence_id
    provider = _FakeProvider(
        FundamentalAnalysis(
            summary="Revenue is available. Net income is missing.",
            claims=[
                Claim(
                    statement="FY2026 revenue was 100 USD.",
                    kind="fact",
                    evidence_ids=[evidence_id],
                )
            ],
        )
    )

    finding = FundamentalAgent(provider).run(AnalysisRequest(subject="AAPL", context=context))
    user_message = provider.messages[1].content

    assert finding.status == "partial"
    assert finding.claims[0].evidence_ids == [evidence_id]
    assert "100" in user_message
    assert "net_profit_margin" in user_message
    assert "Net income is missing." in user_message
    assert provider.prompt_revision == "uc1_system@v1+fundamental_analysis@v1"
