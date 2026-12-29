"""Fundamental agent uses the shared snapshot. Completions are mocked."""

import json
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
from app.services.llm_provider import ChatMessage, LLMTurn, LLMUnavailable, ToolCall
from app.tools.financial_tools import execute_financial_tool


class _FakeProvider:
    def __init__(self, analysis: FundamentalAnalysis, turns: list[LLMTurn] | None = None) -> None:
        self.analysis = analysis
        self.turns = list(turns or [])
        self.messages: list[ChatMessage] = []
        self.input_items: list[dict] = []
        self.prompt_revision: str | None = None
        self.tools: list[dict] | None = None

    def complete(self, messages, *, model=None, prompt_revision=None):
        raise AssertionError("fundamental analysis uses tool turns")

    def complete_structured(
        self,
        messages: list[ChatMessage],
        schema: type[BaseModel],
        *,
        model: str | None = None,
        prompt_revision: str | None = None,
    ):
        raise AssertionError("fundamental analysis uses tool turns")

    def complete_turn(
        self,
        input_items: list[dict],
        *,
        tools: list[dict] | None = None,
        model: str | None = None,
        prompt_revision: str | None = None,
    ) -> LLMTurn:
        self.input_items = input_items
        self.tools = tools
        self.prompt_revision = prompt_revision
        self.messages = [
            ChatMessage(role=item["role"], content=item["content"])
            for item in input_items
            if "role" in item
        ]
        if self.turns:
            return self.turns.pop(0)
        return LLMTurn(content=self.analysis.model_dump_json())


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
    assert finding.claims[0].verification == "verified"
    assert "100" in user_message
    assert "net_profit_margin" in user_message
    assert "Net income is missing." in user_message
    assert provider.prompt_revision == "uc1_system@v1+fundamental_analysis@v2"
    assert provider.tools is not None
    assert provider.tools[0]["name"] == "get_financial_indicator"


def test_invalid_tool_arguments_are_rejected_before_lookup():
    result = execute_financial_tool(_context(), "get_financial_indicator", '{"metric":"ebitda"}')

    assert json.loads(result) == {"error": "invalid_arguments"}


def test_agent_uses_a_validated_indicator_tool_result():
    context = _context()
    evidence_id = context.financial_facts[0].evidence.evidence_id
    analysis = FundamentalAnalysis(
        summary="The calculated net profit margin is 20%.",
        claims=[
            Claim(
                statement="The supplied net profit margin is 20%.",
                kind="fact",
                evidence_ids=[evidence_id],
            )
        ],
    )
    provider = _FakeProvider(
        analysis,
        turns=[
            LLMTurn(
                tool_calls=[
                    ToolCall(
                        call_id="call_1",
                        name="get_financial_indicator",
                        arguments='{"metric":"net_profit_margin"}',
                    )
                ]
            ),
            LLMTurn(content=analysis.model_dump_json()),
        ],
    )

    finding = FundamentalAgent(provider).run(AnalysisRequest(subject="AAPL", context=context))
    tool_output = provider.input_items[-1]

    assert finding.summary == "The calculated net profit margin is 20%."
    assert finding.claims[0].verification == "verified"
    assert tool_output["type"] == "function_call_output"
    assert "net_profit_margin" in tool_output["output"]
    assert "20" in tool_output["output"]


def test_agent_stops_after_the_tool_call_limit():
    provider = _FakeProvider(
        FundamentalAnalysis(summary="unused"),
        turns=[
            LLMTurn(
                tool_calls=[
                    ToolCall(
                        call_id=f"call_{index}",
                        name="get_financial_indicator",
                        arguments='{"metric":"net_profit_margin"}',
                    )
                ]
            )
            for index in range(4)
        ],
    )

    try:
        FundamentalAgent(provider).run(AnalysisRequest(subject="AAPL", context=_context()))
    except LLMUnavailable as error:
        assert error.code == "tool_limit"
    else:
        raise AssertionError("expected the tool-call limit")


def test_unsupported_numerical_claim_is_marked_unverified():
    context = _context()
    evidence_id = context.financial_facts[0].evidence.evidence_id
    provider = _FakeProvider(
        FundamentalAnalysis(
            summary="The model stated an unsupported revenue figure.",
            claims=[
                Claim(
                    statement="FY2026 revenue was 999 USD.",
                    kind="fact",
                    evidence_ids=[evidence_id],
                )
            ],
        )
    )

    finding = FundamentalAgent(provider).run(AnalysisRequest(subject="AAPL", context=context))

    assert finding.claims[0].verification == "unverified"
    assert finding.status == "partial"


def test_complete_data_returns_a_complete_verified_finding():
    context = _context()
    evidence_id = context.financial_facts[0].evidence.evidence_id
    provider = _FakeProvider(
        FundamentalAnalysis(
            summary="FY2026 revenue and the calculated margin are available.",
            claims=[
                Claim(
                    statement="FY2026 revenue was 100 USD.",
                    kind="fact",
                    evidence_ids=[evidence_id],
                ),
                Claim(
                    statement="The supplied net profit margin is 20%.",
                    kind="fact",
                    evidence_ids=[evidence_id],
                ),
            ],
        )
    )

    finding = FundamentalAgent(provider).run(AnalysisRequest(subject="AAPL", context=context))

    assert finding.status == "complete"
    assert [claim.verification for claim in finding.claims] == ["verified", "verified"]
    assert "100" in provider.messages[1].content
    assert "net_profit_margin" in provider.messages[1].content


def test_incomplete_data_keeps_supported_claims_and_marks_partial():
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
    context.performance.append(
        FinancialIndicator(
            metric="operating_margin",
            value=None,
            unit="%",
            period_end=date(2026, 9, 26),
            formula="Operating income * 100 / revenue",
            inputs=[],
            status="unavailable",
            reason="Operating income is missing.",
        )
    )
    evidence_id = context.financial_facts[0].evidence.evidence_id
    provider = _FakeProvider(
        FundamentalAnalysis(
            summary="Revenue is available. Net income and operating margin are missing.",
            claims=[
                Claim(
                    statement="FY2026 revenue was 100 USD.",
                    kind="fact",
                    evidence_ids=[evidence_id],
                ),
                Claim(
                    statement="Operating margin cannot be assessed from the supplied data.",
                    kind="interpretation",
                ),
            ],
        )
    )

    finding = FundamentalAgent(provider).run(AnalysisRequest(subject="AAPL", context=context))
    user_message = provider.messages[1].content

    assert finding.status == "partial"
    assert finding.claims[0].verification == "verified"
    assert finding.claims[1].verification == "verified"
    assert "Net income is missing." in user_message
    assert "Operating income is missing." in user_message
    assert "operating_margin" in user_message


def test_invalid_structured_agent_result_is_rejected():
    provider = _FakeProvider(
        FundamentalAnalysis(summary="unused"),
        turns=[LLMTurn(content='{"summary":""}')],
    )

    try:
        FundamentalAgent(provider).run(AnalysisRequest(subject="AAPL", context=_context()))
    except LLMUnavailable as error:
        assert error.code == "invalid_structured_output"
    else:
        raise AssertionError("expected invalid structured output")
