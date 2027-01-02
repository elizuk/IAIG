"""Fundamental agent uses the shared snapshot. Completions are mocked."""

import json
from datetime import UTC, date, datetime
from decimal import Decimal

import httpx
import pytest
from pydantic import HttpUrl, ValidationError

from app.agents.fundamental_agent import FundamentalAgent
from app.models.schemas import (
    AnalysisContext,
    AnalysisRequest,
    AnnualPE,
    Claim,
    ClaimStatement,
    ClosingPrice,
    CompanyIdentity,
    CompanyListing,
    DataIssue,
    Evidence,
    FinancialFact,
    FinancialIndicator,
    FundamentalAnalysis,
    MarketIndicator,
    MetricAnalysis,
    SplitCheck,
)
from app.services.claim_verification import format_value, metric_lookup, verify_claims
from app.services.financial_calculator import calculate_cash_flow, calculate_historical_performance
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
        required_tool=None,
        tools: list[dict] | None = None,
        model: str | None = None,
        prompt_revision: str | None = None,
    ) -> LLMTurn:
        assert issubclass(schema, FundamentalAnalysis)
        self.required_tool = required_tool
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
    provider = _FakeProvider(FundamentalAnalysis(summary="unused", selected_metrics=[], claims=[]))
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
            selected_metrics=["m01"],
            claims=[],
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
    assert provider.prompt_revision == "uc1_system@v1+fundamental_analysis@v9"
    assert provider.tools is not None
    assert provider.tools[0]["name"] == "get_financial_indicator"


def test_invalid_tool_arguments_are_rejected_before_lookup():
    result = execute_financial_tool(_context(), "get_financial_indicator", '{"metric":"ebitda"}')

    assert json.loads(result) == {"error": "invalid_arguments"}


def test_agent_uses_a_validated_indicator_tool_result(monkeypatch, caplog):
    context = _context()
    indicator = context.performance[0]
    ref = next(k for k, v in metric_lookup(context).items() if v is indicator)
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
        spec = fmt["schema"]
        for field in (
            spec["properties"]["selected_metrics"],
            spec["$defs"]["ClaimStatement"]["properties"]["metric_refs"],
        ):
            assert field["items"]["enum"] == ["m01", "m02", "m03"]
        assert "verification" not in str(fmt["schema"])
        assert json["include"] == ["reasoning.encrypted_content"]
        assert json["store"] is False and json["tools"]
        items = json["input"]
        assert indicator.formula not in items[1]["content"]
        assert ref not in items[1]["content"] and "ev_" not in items[1]["content"]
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
                    selected_metrics=["m03"],
                    claims=[],
                ).model_dump_json()
            }
        return httpx.Response(200, json=payload, request=httpx.Request("POST", url))

    monkeypatch.setattr(httpx, "post", post)
    with caplog.at_level("INFO"):
        finding = FundamentalAgent(OpenAILLMProvider(api_key="fixture")).run(
            AnalysisRequest(subject="AAPL", context=context)
        )
    assert finding.claims[0].verification == "verified"
    assert finding.claims[0].metric_refs == [ref]
    assert finding.claims[0].result == indicator
    assert finding.claims[0].evidence_ids == [f.evidence.evidence_id for f in indicator.inputs]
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
        FundamentalAnalysis(summary="unused", selected_metrics=[], claims=[]),
        turns=[LLMTurn(tool_calls=calls[i : i + batch_size]) for i in range(0, 4, batch_size)],
    )
    agent = FundamentalAgent(provider)
    with caplog.at_level("INFO"):
        if batch_size == 1:
            # A provider violating the final tool-free request cannot start a new round.
            with pytest.raises(LLMUnavailable) as error:
                agent.run(AnalysisRequest(subject="AAPL", context=_context()))
            assert error.value.code == "tool_limit"
        else:
            finding = agent.run(AnalysisRequest(subject="AAPL", context=_context()))
            assert finding.limitations == ["tool_limit"]
            assert json.loads(provider.input_items[-1]["output"]) == {"error": "tool_limit"}
    assert provider.tools is None
    assert caplog.text.count("Financial tool executed") == 3


def _run(context, selected, claims=(), summary="Review the supplied financial results."):
    aliases = {key: f"m{i:02}" for i, key in enumerate(metric_lookup(context), 1)}

    def encode(refs):
        return [aliases.get(ref, ref) for ref in refs]

    analysis = FundamentalAnalysis(
        summary=summary,
        selected_metrics=encode(selected),
        claims=[c.model_copy(update={"metric_refs": encode(c.metric_refs)}) for c in claims],
    )
    provider = _FakeProvider(analysis)
    finding = FundamentalAgent(provider).run(AnalysisRequest(subject="AAPL", context=context))
    payload = json.loads(provider.messages[1].content.split("AnalysisContext:\n")[1])["metrics"]
    for key, item in metric_lookup(context).items():
        entry = payload[aliases[key]]
        if isinstance(item, AnnualPE):
            assert entry["session_date"] == str(item.price.session_date)
        if isinstance(item, FinancialIndicator):
            assert entry["status"] == item.status
            if item.comparison_period_end:
                assert entry["comparison_period_end"] == str(item.comparison_period_end)
        if getattr(item, "period_end", None):
            assert entry["period_end"] == str(item.period_end)
    return finding


def _prose(ref, text="Profitability may be under pressure.", kind="interpretation", ids=()):
    return ClaimStatement(kind=kind, statement=text, metric_refs=[ref], evidence_ids=list(ids))


@pytest.fixture
def enriched():
    context = _context()
    month = MarketIndicator(
        metric="price_return_1m",
        value=Decimal("2.34567"),
        period_start=date(2026, 11, 10),
        period_end=date(2026, 12, 10),
        observations=2,
        formula="(end_close / start_close - 1) * 100",
        evidence=Evidence(source="Massive", url="https://example.com/history", locator="results"),
        status="available",
    )
    quarter = month.model_copy(
        update={
            "metric": "price_return_3m",
            "period_start": date(2026, 9, 10),
            "value": Decimal("-5"),
        }
    )
    context.market_indicators = [month, quarter]
    return context


def test_market_facts_and_mixed_interpretation(enriched):
    metrics = metric_lookup(enriched, include_market=True)
    revenue, _, _, month, quarter = metrics
    assert month.endswith(":price_return_1m:2026-11-10:2026-12-10")
    assert metrics[month] is enriched.market_indicators[0]
    analysis = MetricAnalysis(
        summary="Mixed evidence.",
        selected_metrics=[month],
        claims=[
            ClaimStatement(
                kind="interpretation",
                statement="Recent returns improved despite uneven sales.",
                metric_refs=[month, quarter, revenue],
                evidence_ids=[],
            ),
            _prose(month, "The return was 99%.", kind="fact"),
            _prose(month, "Returns improved by 2.35%."),
        ],
    )
    claims, limitations = verify_claims(metrics, analysis)
    first, second, sales, interpretation, invented, rounded = claims
    assert limitations == ["Review quantity in claim 6."]
    source = metrics[month].evidence.evidence_id
    assert first.evidence_ids == second.evidence_ids == [source]
    assert first.verification == second.verification == sales.verification == "verified"
    assert first.statement == "Price return 1m (2026-11-10 to 2026-12-10) was 2.35%."
    assert first.result.value == Decimal("2.34567") and first.result.unit == "%"
    assert Claim.model_validate_json(first.model_dump_json()) == first
    assert interpretation.verification == "unchecked"
    assert interpretation.evidence_ids == [source, *sales.evidence_ids]
    assert invented.verification == "unverified"
    assert rounded.verification == "unchecked"
    assert invented.result is rounded.result is None
    with pytest.raises(ValidationError):
        Claim.model_validate({**first.model_dump(), "evidence_ids": sales.evidence_ids})


def test_unavailable_market_result_cannot_verify(enriched):
    item = enriched.market_indicators[0]
    item.status, item.value, item.reason = "unavailable", None, "Missing starting close."
    metrics = metric_lookup(enriched, include_market=True)
    ref = next(key for key, value in metrics.items() if value is item)
    analysis = MetricAnalysis(summary="Limited.", selected_metrics=[ref], claims=[_prose(ref)])
    claims, limitations = verify_claims(metrics, analysis)
    assert claims == []
    assert limitations == ["Unavailable (price_return_1m). Missing starting close."]
    analysis.claims[0].metric_refs.append(next(iter(metrics)))
    facts, _ = verify_claims(metrics, analysis)
    assert [c.verification for c in facts] == ["verified", "unverified"]
    assert facts[0].result is enriched.financial_facts[0]
    with pytest.raises(ValidationError):
        Claim(
            kind="fact",
            statement="Unsupported.",
            verification="verified",
            result=item,
            metric_refs=[ref],
            evidence_ids=[item.evidence.evidence_id],
        )


def test_market_reference_scope_and_conflicts(enriched):
    item = enriched.market_indicators[0]
    original = metric_lookup(enriched, include_market=True)
    ref = next(key for key, value in original.items() if value is item)
    other = enriched.model_copy(update={"gathered_at": datetime(2026, 12, 12, tzinfo=UTC)})
    assert ref not in metric_lookup(other, include_market=True)
    enriched.market_indicators.append(item.model_copy())
    assert metric_lookup(enriched, include_market=True) == original
    enriched.market_indicators.append(item.model_copy(update={"value": Decimal(0)}))
    metrics = metric_lookup(enriched, include_market=True)
    assert set(metrics) == set(original) - {ref}
    analysis = MetricAnalysis(summary="Invalid.", selected_metrics=[ref, "unknown"], claims=[])
    claims, _ = verify_claims(metrics, analysis)
    assert len(claims) == 2 and all(c.verification == "unverified" for c in claims)


def test_fundamental_ignores_market_indicators(enriched):
    def run(context):
        provider = _FakeProvider(
            FundamentalAnalysis(summary="Sales.", selected_metrics=["m01"], claims=[])
        )
        finding = FundamentalAgent(provider).run(AnalysisRequest(subject="AAPL", context=context))
        return provider.messages, provider.tools, finding

    plain = _context()
    assert metric_lookup(enriched) == metric_lookup(plain)
    assert run(enriched) == run(plain)
    tool = "get_financial_indicator"
    args = '{"metric":"net_profit_margin"}'
    assert execute_financial_tool(enriched, tool, args) == execute_financial_tool(plain, tool, args)
    assert json.loads(execute_financial_tool(enriched, tool, '{"metric":"price_return_1m"}')) == {
        "error": "invalid_arguments"
    }


def test_uncited_ninth_fact_preserves_supported_claims(monkeypatch):
    context = _context()
    selected = ["m01", "m02", "m03"]
    analysis = FundamentalAnalysis(
        summary="Unsupported conclusion.",
        selected_metrics=selected,
        claims=[
            *[_prose(selected[0], f"Operating context {label}.") for label in "ABCDE"],
            ClaimStatement(kind="fact", statement="Unsupported.", metric_refs=[], evidence_ids=[]),
        ],
    )
    calls = []

    def post(url, **kwargs):
        calls.append(kwargs["json"])
        return httpx.Response(
            200,
            json={"output_text": analysis.model_dump_json()},
            request=httpx.Request("POST", url),
        )

    monkeypatch.setattr(httpx, "post", post)
    agent = FundamentalAgent(OpenAILLMProvider(api_key="fixture", model="gpt-6-luna"))
    finding = agent.run(AnalysisRequest(subject="AAPL", context=context))
    assert len(calls) == 1
    assert finding.status == "partial" and "Unsupported conclusion" not in finding.summary
    assert [claim.verification for claim in finding.claims] == ["verified"] * 3 + [
        "unchecked"
    ] * 5 + ["unverified"]
    assert finding.claims[8].kind == "fact" and finding.claims[8].evidence_ids == []
    assert type(finding).model_validate_json(finding.model_dump_json()) == finding
    schema = calls[0]["text"]["format"]["schema"]
    assert "selected_metrics" in schema["required"]
    statement = schema["$defs"]["ClaimStatement"]
    assert set(statement["required"]) == {"kind", "statement", "metric_refs", "evidence_ids"}
    assert "result" not in str(schema) and not statement["additionalProperties"]
    citations = statement["properties"]["evidence_ids"]
    assert "minItems" not in citations and citations["items"]["pattern"] == "^ev_[0-9a-f]{16}$"


@pytest.mark.parametrize(
    "invalid", [{"result": {"value": "999"}}, {"metric_refs": None}, {"verification": "verified"}]
)
def test_model_cannot_supply_financial_results_or_override_verification(monkeypatch, invalid):
    context = _context()
    ref = next(iter(metric_lookup(context)))
    output = {
        "summary": "Sales.",
        "selected_metrics": [ref],
        "claims": [{**_prose(ref).model_dump(), **invalid}],
    }
    monkeypatch.setattr(
        httpx,
        "post",
        lambda url, **kw: httpx.Response(
            200, json={"output_text": json.dumps(output)}, request=httpx.Request("POST", url)
        ),
    )
    agent = FundamentalAgent(OpenAILLMProvider(api_key="fixture"))
    with pytest.raises(LLMUnavailable) as error:
        agent.run(AnalysisRequest(subject="AAPL", context=context))
    assert error.value.code == "invalid_structured_output"


def test_negative_income_round_trips_without_rounding_the_source():
    context = _context()
    context.performance = []
    income = context.financial_facts[1]
    income.value = Decimal("-42123.4567")
    key = next(k for k, item in metric_lookup(context).items() if item is income)
    finding = _run(context, [key])
    (fact,) = type(finding).model_validate_json(finding.model_dump_json()).claims
    assert fact.verification == "verified" and "-42,123.46 USD" in fact.statement
    assert fact.result.value == income.value
    assert fact.evidence_ids == [income.evidence.evidence_id]


def test_current_and_historical_results_have_distinct_sources_and_comparison_dates():
    context = _context()
    current = context.financial_facts[0]
    prior = current.model_copy(
        update={
            "fiscal_year": 2025,
            "period_start": date(2024, 9, 29),
            "period_end": date(2025, 9, 27),
            "value": Decimal("80"),
            "evidence": _evidence().model_copy(update={"accession_number": "0000320193-25-000001"}),
        }
    )
    context.historical_facts[prior.period_end] = [prior]
    context.performance = calculate_historical_performance(
        {current.period_end: (context.financial_facts, []), prior.period_end: ([prior], [])}
    )
    metrics = metric_lookup(context)
    now, old = [key for key, item in metrics.items() if item.metric == "revenue"]
    growth = next(key for key, item in metrics.items() if item.metric == "revenue_growth_yoy")
    finding = _run(
        context,
        [old, now, old, growth],
        [
            _prose(growth, "FY2026 revenue increased compared with FY2025."),
            _prose(now, "Demand could weaken.", "scenario"),
        ],
    )
    assert finding.status == "complete" and "not independently verified" in finding.summary
    previous, latest, comparison, trend, scenario = finding.claims
    assert previous.result is prior and latest.result is current
    assert previous.evidence_ids != latest.evidence_ids
    assert comparison.result.comparison_period_end == prior.period_end
    assert comparison.result.value == Decimal("25")
    assert (
        trend.evidence_ids == comparison.evidence_ids == latest.evidence_ids + previous.evidence_ids
    )
    assert trend.verification == scenario.verification == "unchecked"


def test_fallback_uses_latest_growth_and_distinct_profitability_without_valuation():
    context = _context()
    revenue = context.financial_facts[0]
    history = {revenue.period_end: (context.financial_facts, [])}
    for year, value in [(2025, "80"), (2024, "50")]:
        prior = revenue.model_copy(
            update={
                "fiscal_year": year,
                "value": Decimal(value),
                "period_start": date(year - 1, 9, 29 if year == 2025 else 30),
                "period_end": date(year, 9, 27 if year == 2025 else 28),
                "evidence": _evidence().model_copy(update={"locator": f"Revenue FY{year}"}),
            }
        )
        history[prior.period_end] = ([prior], [])
    context.performance = calculate_historical_performance(history)
    refs = [
        key
        for key, item in metric_lookup(context).items()
        if item.metric in ("revenue_growth_yoy", "net_profit_margin") and item.status == "available"
    ]
    finding = _run(context, list(reversed(refs)), summary="Unsupported 900% forecast.")
    assert len(finding.claims) == 3 and finding.status == "partial"
    assert "Deterministic fallback" in finding.summary and "900%" not in finding.summary
    assert "25.00%" in finding.summary and "60.00%" not in finding.summary
    assert "Net profit margin" in finding.summary and "P/E" not in finding.summary


def test_conflicting_input_excludes_its_indicator_but_preserves_other_facts():
    context = _context()
    revenue, income, margin = metric_lookup(context)
    context.financial_facts.append(
        context.financial_facts[0].model_copy(update={"value": Decimal("99")})
    )
    assert list(metric_lookup(context)) == [income]
    assert _run(context, [revenue, margin, income]).status == "partial"


def test_unknown_unavailable_and_foreign_selections_are_partial():
    context = _context()
    revenue, income, margin = metric_lookup(context)
    other = context.model_copy(deep=True)
    other.company.cik = "0000000001"
    foreign = next(iter(metric_lookup(other)))
    context.performance[0].status = "unavailable"
    context.performance[0].value = None
    context.performance[0].reason = "Conflicting revenue."
    finding = _run(
        context,
        [income, margin, foreign, revenue.replace("2026", "2024"), "missing"],
        [_prose(foreign)],
    )
    assert finding.status == "partial"
    assert finding.claims[0].verification == "verified"
    assert finding.limitations == ["Unavailable (net_profit_margin). Conflicting revenue."]
    assert len(finding.claims) == 5
    assert all(c.verification == "unverified" for c in finding.claims[1:])
    assert all(c.result is None for c in finding.claims[1:])


def test_missing_debt_is_one_sourced_limitation_and_keeps_safe_summary():
    context = _context()
    reason = "Missing annual USD balance for ShortTermBorrowings. Debt coverage is incomplete."
    context.financial_health = [
        FinancialIndicator(
            metric=name,
            unit=unit,
            status="unavailable",
            reason=reason,
            period_end=date(2026, 9, 26),
            value=None,
            inputs=[],
            formula="unused",
        )
        for name, unit in [("total_debt", "USD"), ("net_debt", "USD"), ("debt_to_equity", "ratio")]
    ]
    metrics = metric_lookup(context)
    debt = [k for k, item in metrics.items() if item in context.financial_health]
    revenue = next(iter(metrics))
    explanation = ClaimStatement(
        kind="interpretation",
        statement="Debt is missing for an invented reason.",
        metric_refs=debt,
        evidence_ids=[],
    )
    finding = _run(context, [revenue, *debt], [explanation], summary="Sales support operations.")
    assert finding.status == "partial" and "Sales support operations." in finding.summary
    assert "not independently verified" in finding.summary
    assert finding.limitations == [f"Unavailable (debt_to_equity, net_debt, total_debt). {reason}"]
    assert "invented" not in finding.model_dump_json()
    assert [c.verification for c in finding.claims] == ["verified"]
    assert all(metrics[k].value is None for k in debt)
    mixed = explanation.model_copy(update={"metric_refs": [revenue, *debt]})
    rejected = _run(context, [revenue], [mixed])
    assert [c.verification for c in rejected.claims] == ["verified", "unverified"]
    assert rejected.status == "partial" and rejected.limitations == finding.limitations
    assert "invented" not in rejected.summary
    missing_only = _run(context, debt)
    assert not missing_only.claims and "no supported financial result" in missing_only.summary
    for bad in [_prose(debt[0], "Debt was 0 USD."), _prose(debt[1], ids=["ev_" + "a" * 16])]:
        partial = _run(context, [revenue], [bad], summary="No debt.")
        assert [c.verification for c in partial.claims] == ["verified", "unverified"]
        assert "No debt." not in partial.summary and partial.claims[0].statement in partial.summary


def test_financial_reference_does_not_verify_model_written_filing_fact():
    context = _context()
    ref = next(iter(metric_lookup(context)))
    claim = _prose(ref, "The FY2026 filing reports positive revenue.", kind="fact")
    finding = _run(context, [ref], [claim])
    assert [c.verification for c in finding.claims] == ["verified", "unverified"]
    assert finding.status == "partial" and "Model summary withheld" in finding.summary


@pytest.mark.parametrize("ids", [[], ["ev_" + "f" * 16], ["invented"]])
def test_no_supported_facts_withholds_summary(ids):
    claim = ClaimStatement(
        kind="fact", statement="Strong demand.", metric_refs=[], evidence_ids=ids
    )
    finding = _run(_context(), [], [claim])
    assert finding.status == "partial" and "no supported financial result" in finding.summary
    assert finding.claims[0].verification == "unverified" and finding.claims[0].evidence_ids == ids
    assert _run(_context(), []).status == "partial"


@pytest.mark.parametrize(
    "text",
    [
        "Growth 2026.",
        "Ratio -3.2.",
        "As of 2026-12-30.",
        "FY2025 sales rose.",
        "Margin times 100.",
        "H20, B200 and iPhone 17.",
        "5G and AWS S3.",
        "Section 301 applies to ZXQ918v7.",
        "Supply depends on X9 [m01].",
    ],
)
def test_digits_alone_are_for_semantic_review(text):
    context = _context()
    ref = next(iter(metric_lookup(context)))
    finding = _run(context, [], [_prose(ref, text)], summary=text)
    assert finding.claims[-1].verification == "unchecked"
    assert not finding.limitations and text in finding.summary


@pytest.mark.parametrize(
    "text",
    [
        "100 USD",
        "15%",
        "15.5 percent",
        "$100 million",
        "USD 250",
        "3.5x",
        "200 basis points",
        "25 bps",
        "15% or $200 at 3.5x",
    ],
)
def test_quantity_warns_once_without_verifying_the_model_amount(text):
    context = _context()
    ref = next(iter(metric_lookup(context)))
    finding = _run(context, [], [_prose(ref), _prose(ref, text)], summary=text)
    assert finding.status == "partial" and "Deterministic fallback" in finding.summary
    fact, _, prose = finding.claims
    assert fact.verification == "verified" and fact.result.value == Decimal("100")
    assert fact.result.unit == "USD"
    assert prose.verification == "unchecked" and prose.statement == text and prose.result is None
    assert finding.limitations == ["Review quantity in claim 3."]


def test_summary_and_model_supplied_financial_ids_cannot_bypass_checks():
    context = _context()
    ref = next(iter(metric_lookup(context)))
    wrong = context.financial_facts[1].evidence.evidence_id
    finding = _run(context, [ref], summary="Sales grew 999%.")
    assert finding.status == "partial" and "999" not in finding.summary
    finding = _run(context, [ref], [_prose(ref, ids=[wrong])])
    assert finding.claims[1].verification == "unverified"
    assert wrong not in finding.claims[0].evidence_ids


def test_aapl_annual_pe_uses_exact_inputs_and_supporting_split_check():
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
    pe = context.annual_pe
    pe.split_check = SplitCheck(
        ticker="AAPL",
        start=eps.period_end,
        end=price.session_date,
        unchanged=True,
        evidence=Evidence(source="Massive", url="https://example.com/splits"),
    )
    key = next(k for k, v in metric_lookup(context).items() if v is pe)
    assert "2026-12-30" in key
    finding = _run(context, [key])
    fact = finding.claims[0]
    assert fact.verification == "verified" and fact.result is pe
    assert fact.result.value == Decimal("37.85968819599109131403118040")
    assert "37.86" in fact.statement and "2026-12-30" in fact.statement
    assert fact.evidence_ids == [x.evidence.evidence_id for x in (eps, price, pe.split_check)]
    assert type(finding).model_validate_json(finding.model_dump_json()) == finding
    partial = _run(context, [*metric_lookup(context), "unsupported"])
    assert partial.status == "partial" and fact.statement in partial.summary
    pe.split_check.end = date(2026, 12, 29)
    assert _run(context, [key]).claims[0].verification == "unverified"


def test_fcf_margin_keeps_formula_constant_separate_from_evidence():
    context = _context()
    context.performance = []
    context.financial_facts = [
        context.financial_facts[0].model_copy(
            update={
                "metric": metric,
                "value": Decimal(value),
                "evidence": _evidence().model_copy(update={"locator": metric}),
            }
        )
        for metric, value in [
            ("operating_cash_flow", 146056000000),
            ("capital_expenditure", 10000000000),
            ("revenue", 478834000000),
        ]
    ]
    context.cash_flow = calculate_cash_flow(context.financial_facts, date(2026, 9, 26))
    refs = [k for k, v in metric_lookup(context).items() if v in context.cash_flow]
    finding = _run(context, refs)
    amount, margin = finding.claims
    assert finding.status == "complete" and amount.result.value == Decimal("136056000000")
    assert margin.result.value == Decimal("28.41402239607045447900525025")
    assert "28.41%" in margin.statement and "* 100" in margin.result.formula
    assert margin.evidence_ids == [f.evidence.evidence_id for f in context.financial_facts]


@pytest.mark.parametrize(
    "value,unit,display",
    [
        ("15.05979656911627951682161471", "%", "15.06%"),
        ("-478834000000", "USD", "-478.83 billion USD"),
        ("-0.00001", "USD/shares", "-0.00001 USD/shares"),
        ("-37.85968819599109131403118040", "ratio", "-37.86"),
    ],
)
def test_display_only_rounding(value, unit, display):
    assert format_value(Decimal(value), unit) == display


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


def test_aliases_are_local_and_invalid_selections_cannot_bypass_resolution():
    first = _context()
    second = _context()
    second.financial_facts.reverse()
    for context in (first, second, first):
        canonical = next(iter(metric_lookup(context)))
        provider = _FakeProvider(
            FundamentalAnalysis(
                summary="Review.",
                selected_metrics=["m01", "m99", "revenue", canonical],
                claims=[_prose("m01"), _prose("net_income")],
            )
        )
        finding = FundamentalAgent(provider).run(AnalysisRequest(subject="AAPL", context=context))
        fact, *invalid, valid_prose, bad_prose = finding.claims
        assert fact.result is context.financial_facts[0]
        assert fact.metric_refs == valid_prose.metric_refs == [canonical]
        assert valid_prose.verification == "unchecked"
        assert len(invalid) == 4
        assert all(c.verification == "unverified" for c in [*invalid, bad_prose])


def test_empty_metric_set_allows_only_empty_reference_arrays(monkeypatch):
    context = _context()
    context.financial_facts.clear()
    context.performance.clear()

    def post(url, **kwargs):
        body = kwargs["json"]
        schema = body["text"]["format"]["schema"]
        assert schema["properties"]["selected_metrics"]["maxItems"] == 0
        assert schema["$defs"]["ClaimStatement"]["properties"]["metric_refs"]["maxItems"] == 0
        assert '"metrics": {}' in body["input"][1]["content"]
        answer = {"summary": "Insufficient data.", "selected_metrics": [], "claims": []}
        return httpx.Response(
            200, json={"output_text": json.dumps(answer)}, request=httpx.Request("POST", url)
        )

    monkeypatch.setattr(httpx, "post", post)
    agent = FundamentalAgent(OpenAILLMProvider(api_key="fixture"))
    finding = agent.run(AnalysisRequest(subject="AAPL", context=context))
    assert finding.status == "partial" and not finding.claims
