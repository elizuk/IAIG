"""Fundamental agent uses the shared snapshot. Completions are mocked."""

import json
from datetime import UTC, date, datetime
from decimal import Decimal

import httpx
import pytest
from pydantic import HttpUrl

from app.agents.fundamental_agent import FundamentalAgent
from app.models.schemas import (
    AnalysisContext,
    AnalysisRequest,
    AnnualPE,
    Claim,
    ClosingPrice,
    CompanyIdentity,
    CompanyListing,
    DataIssue,
    Evidence,
    FinancialFact,
    FinancialIndicator,
    FundamentalAnalysis,
)
from app.services.claim_verification import verify_claims
from app.services.llm_provider import (
    OpenAILLMProvider,
    ChatMessage,
    LLMTurn,
    LLMUnavailable,
    ToolCall,
)
from app.tools.financial_tools import execute_financial_tool


class _FakeProvider:
    def __init__(self, analysis: FundamentalAnalysis, turns: list[LLMTurn] | None = None) -> None:
        self.analysis = analysis
        self.turns = list(turns or [])
        self.messages: list[ChatMessage] = []
        self.input_items: list[dict] = []
        self.prompt_revision: str | None = None
        self.tools: list[dict] | None = None

    def complete_turn(
        self,
        input_items: list[dict],
        *,
        schema,
        tools: list[dict] | None = None,
        model: str | None = None,
        prompt_revision: str | None = None,
    ) -> LLMTurn:
        assert schema is FundamentalAnalysis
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
        return LLMTurn(parsed=self.analysis)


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
    context = AnalysisContext(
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
    revenue = context.financial_facts[0]
    income = revenue.model_copy(
        update={
            "metric": "net_income",
            "value": Decimal("20"),
            "evidence": evidence.model_copy(update={"locator": "Item 8 income"}),
        }
    )
    margin = context.performance[0]
    if issues:
        margin.status = "unavailable"
        margin.reason = "Net income is missing."
        margin.value = None
        margin.inputs = [revenue]
    else:
        context.financial_facts.append(income)
        margin.inputs = [income, revenue]
    return context


def test_missing_context_does_not_call_the_model():
    provider = _FakeProvider(FundamentalAnalysis(summary="unused", claims=[]))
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
    assert provider.prompt_revision == "uc1_system@v1+fundamental_analysis@v5"
    assert provider.tools is not None
    assert provider.tools[0]["name"] == "get_financial_indicator"


def test_invalid_tool_arguments_are_rejected_before_lookup():
    result = execute_financial_tool(_context(), "get_financial_indicator", '{"metric":"ebitda"}')

    assert json.loads(result) == {"error": "invalid_arguments"}


def test_agent_uses_a_validated_indicator_tool_result(monkeypatch, caplog):
    context = _context()
    indicator = context.performance[0]
    ids = [fact.evidence.evidence_id for fact in indicator.inputs]
    output = [
        {"type": "reasoning", "id": "rs_1", "summary": [], "encrypted_content": "private"},
        {
            "type": "function_call",
            "id": "fc_1",
            "call_id": "call_1",
            "name": "get_financial_indicator",
            "arguments": '{"metric":"net_profit_margin"}',
        },
    ]

    def post(url, *, json, **kwargs):
        fmt = json["text"]["format"]
        assert fmt["strict"] and fmt["name"] == "FundamentalAnalysis"
        assert "verification" not in str(fmt["schema"])
        assert json["include"] == ["reasoning.encrypted_content"]
        assert json["store"] is False and json["tools"]
        items = json["input"]
        assert indicator.formula not in items[1]["content"]
        if len(items) == 2:
            payload = {"output": output}
        else:
            assert items[2:-1] == output
            assert items[-1] == {
                "type": "function_call_output",
                "call_id": "call_1",
                "output": indicator.model_dump_json(),
            }
            payload = {
                "output_text": FundamentalAnalysis(
                    summary="Margin available.",
                    claims=[Claim(statement="Margin was 20%.", kind="fact", evidence_ids=ids)],
                ).model_dump_json()
            }
        return httpx.Response(200, json=payload, request=httpx.Request("POST", url))

    monkeypatch.setattr(httpx, "post", post)
    with caplog.at_level("INFO"):
        finding = FundamentalAgent(OpenAILLMProvider(api_key="fixture")).run(
            AnalysisRequest(subject="AAPL", context=context)
        )
    assert finding.claims[0].verification == "verified"
    assert "private" not in caplog.text


@pytest.mark.parametrize("batch_size", [1, 4])
def test_agent_stops_after_the_tool_call_limit(batch_size, caplog):
    calls = [
        ToolCall(
            call_id=f"call_{index}",
            name="get_financial_indicator",
            arguments='{"metric":"net_profit_margin"}',
        )
        for index in range(4)
    ]
    provider = _FakeProvider(
        FundamentalAnalysis(summary="unused", claims=[]),
        turns=[LLMTurn(tool_calls=calls[i : i + batch_size]) for i in range(0, 4, batch_size)],
    )
    with caplog.at_level("INFO"), pytest.raises(LLMUnavailable) as error:
        FundamentalAgent(provider).run(AnalysisRequest(subject="AAPL", context=_context()))
    assert error.value.code == "tool_limit"
    assert caplog.text.count("Financial tool executed") == (3 if batch_size == 1 else 0)


def test_uncited_ninth_fact_preserves_supported_claims(monkeypatch):
    context = _context()
    revenue, income = [item.evidence.evidence_id for item in context.financial_facts]
    claims = [
        {"kind": "fact", "statement": "Revenue was 100 USD.", "evidence_ids": [revenue]},
        {"kind": "fact", "statement": "Net income was 20 USD.", "evidence_ids": [income]},
        {"kind": "fact", "statement": "Net margin was 20%.", "evidence_ids": [income, revenue]},
        *[
            {
                "kind": "interpretation",
                "statement": f"Operating context {label}.",
                "evidence_ids": [revenue],
            }
            for label in "ABCDE"
        ],
        {"kind": "fact", "statement": "Revenue was 100 USD.", "evidence_ids": []},
    ]
    output = json.dumps({"summary": "Unsupported conclusion.", "claims": claims})
    calls = []

    def post(url, **kwargs):
        calls.append(kwargs["json"])
        return httpx.Response(200, json={"output_text": output}, request=httpx.Request("POST", url))

    monkeypatch.setattr(httpx, "post", post)
    agent = FundamentalAgent(OpenAILLMProvider(api_key="fixture", model="gpt-6-luna"))
    finding = agent.run(AnalysisRequest(subject="AAPL", context=context))
    assert len(calls) == 1
    assert finding.status == "partial" and "Unsupported conclusion" not in finding.summary
    assert [claim.verification for claim in finding.claims] == [
        "verified",
        "verified",
        "verified",
        *(["unchecked"] * 5),
        "unverified",
    ]
    assert finding.claims[8].kind == "fact" and finding.claims[8].evidence_ids == []
    assert type(finding).model_validate_json(finding.model_dump_json()) == finding
    schema = calls[0]["text"]["format"]["schema"]
    citations = schema["$defs"]["ClaimStatement"]["properties"]["evidence_ids"]
    assert citations["minItems"] == 1
    assert citations["items"]["pattern"] == "^ev_[0-9a-f]{16}$"


@pytest.mark.parametrize("ids", [[], ["ev_" + "f" * 16], ["invented"]])
def test_no_supported_facts_withholds_summary(ids):
    context = _context()
    source = context.financial_facts[0].evidence.evidence_id
    analysis = FundamentalAnalysis.model_validate(
        {
            "summary": "Unsupported conclusion",
            "claims": [
                {"kind": "fact", "statement": "Revenue was 100 USD.", "evidence_ids": ids},
                {
                    "kind": "interpretation",
                    "statement": "Demand looks resilient.",
                    "evidence_ids": [source],
                },
                {
                    "kind": "scenario",
                    "statement": "Demand could decline.",
                    "evidence_ids": [source],
                },
            ],
        }
    )
    finding = FundamentalAgent(_FakeProvider(analysis)).run(
        AnalysisRequest(subject="AAPL", context=context)
    )
    assert finding.status == "partial" and "no factual claim" in finding.summary
    assert [c.verification for c in finding.claims] == ["unverified", "unchecked", "unchecked"]
    assert finding.claims[0].evidence_ids == ids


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
                    evidence_ids=[
                        item.evidence.evidence_id for item in context.performance[0].inputs
                    ],
                ),
            ],
        )
    )

    finding = FundamentalAgent(provider).run(AnalysisRequest(subject="AAPL", context=context))

    assert finding.status == "complete"
    assert "not independently verified" in finding.summary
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
    assert finding.claims[1].verification == "unverified"
    assert "Net income is missing." in user_message
    assert "Operating income is missing." in user_message
    assert "operating_margin" in user_message


@pytest.mark.parametrize("kind", ["fact", "scenario", "interpretation"])
def test_valid_references_alone_do_not_verify_prose(kind):
    context = _context()
    source = context.financial_facts[0].evidence.evidence_id
    claim = Claim(statement="Growth is strong.", kind=kind, evidence_ids=[source])
    assert verify_claims(context, [claim])[0].verification == "unchecked"


def test_aapl_annual_pe_with_session_date_and_exact_inputs():
    context = _context()
    price = ClosingPrice(
        ticker="AAPL",
        close=Decimal("339.98"),
        currency="USD",
        adjusted=False,
        session_date=date(2026, 12, 30),
        source="Massive",
        evidence=Evidence(source="Massive", url="https://example.com/AAPL"),
    )
    eps = context.financial_facts[0].model_copy(
        update={
            "metric": "diluted_eps",
            "unit": "USD/shares",
            "value": Decimal("8.98"),
            "evidence": _evidence().model_copy(update={"locator": "Item 8 diluted EPS"}),
        }
    )
    context.closing_price = price
    context.annual_pe = AnnualPE(
        price=price,
        inputs=[eps],
        value=price.close / eps.value,
        status="available",
        period_start=eps.period_start,
        period_end=eps.period_end,
    )
    statement = (
        "Apple's annual P/E was 37.85968819599109131403118040, calculated using the "
        "unadjusted closing price of 339.98 USD on 2026-12-30 and diluted EPS of "
        "8.98 USD/shares for FY 2026."
    )
    ids = [price.evidence.evidence_id, eps.evidence.evidence_id]
    for old, new, expected in [
        ("2026-12-30", "2026-12-30", "verified"),
        ("2026-12-30", "2026-12-29", "unverified"),
        ("2026-12-30", "2026-02-30", "unverified"),
        ("339.98", "339.99", "unverified"),
        ("118040", "118041", "unverified"),
    ]:
        claim = Claim(statement=statement.replace(old, new), kind="fact", evidence_ids=ids)
        assert verify_claims(context, [claim])[0].verification == expected

    unrelated = Claim(
        statement="Diluted EPS was 8.98 USD/shares on 2026-12-30.",
        kind="fact",
        evidence_ids=[eps.evidence.evidence_id],
    )
    assert verify_claims(context, [unrelated])[0].verification == "unverified"


def test_negative_values_and_dates_require_the_cited_source():
    context = _context()
    income = context.financial_facts[1]
    income.value = Decimal("-42")
    for value, expected in [("-42", "verified"), ("42", "unverified"), ("-41", "unverified")]:
        claim = Claim(
            statement=f"Income was {value} USD through 2026-09-26.",
            kind="fact",
            evidence_ids=[income.evidence.evidence_id],
        )
        assert verify_claims(context, [claim])[0].verification == expected


def test_numbers_require_their_own_sources_and_all_indicator_inputs():
    context = _context()
    margin = context.performance[0]
    income, revenue = [item.evidence.evidence_id for item in margin.inputs]
    margin.inputs[0].value = Decimal("40")
    margin.inputs[1].value = Decimal("200")

    def check(text, ids):
        claim = Claim(statement=text, kind="fact", evidence_ids=ids)
        return verify_claims(context, [claim])[0].verification

    assert check("Margin 200%", [revenue]) == "unverified"
    assert check("Revenue 200", [income]) == "unverified"
    assert check("Revenue 200", [income, revenue]) == "unverified"
    assert check("Revenue 200", ["ev_" + "f" * 16]) == "unverified"
    assert check("Revenue 2026 USD", [revenue]) == "unverified"
    assert check("Revenue 200 million", [revenue]) == "unverified"
    assert check("Margin 20%", [revenue]) == "unverified"
    assert check("Margin 20%", [revenue, income]) == "verified"
    assert check("Margin 20% and 99%", [revenue, income]) == "unverified"
    margin.inputs = []
    assert check("Margin 20%", [revenue]) == "unverified"


def test_tool_rejects_unknown_names_and_extra_fields_without_logging_values(caplog):
    with caplog.at_level("INFO"):
        assert json.loads(execute_financial_tool(_context(), "private", "{}")) == {
            "error": "unknown_tool"
        }
        result = execute_financial_tool(
            _context(), "get_financial_indicator", '{"metric":"annual_pe","private":true}'
        )
        assert json.loads(result) == {"error": "invalid_arguments"}
    assert "private" not in caplog.text
    missing = execute_financial_tool(
        _context(), "get_financial_indicator", '{"metric":"annual_pe"}'
    )
    assert json.loads(missing)["status"] == "unavailable"
