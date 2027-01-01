"""Standalone Market analysis with fixed acquisition and structured responses."""

import json
from datetime import date
from unittest.mock import Mock

import pytest

from app import cli
from app.agents.market_agent import MarketAgent
from app.models.schemas import AnalysisRequest, DataIssue, MarketFinding
from app.services.claim_verification import metric_lookup
from app.services.financial_calculator import calculate_historical_performance
from app.services.llm_provider import LLMProvider, LLMUnavailable
from tests.test_company_snapshot import (
    history as history,
    snapshot_api as snapshot_api,
    valuation as valuation,
)


@pytest.fixture
def context(history):
    snapshot = cli.get_company_snapshot_service().gather("AAPL", include_market_history=True)
    snapshot.issues = [
        DataIssue(
            component="financials",
            code="missing_fact",
            metric="capital_expenditure",
            message="Unrelated capex gap.",
        )
    ]
    years = {date(2024, 9, 28): (snapshot.financial_facts, [])}
    for year in range(2021, 2024):
        end = date(year, 9, 30)
        facts = [
            fact.model_copy(
                update={
                    "period_start": date(year - 1, 10, 1),
                    "period_end": end,
                    "fiscal_year": year,
                }
            )
            for fact in snapshot.financial_facts
        ]
        years[end] = (facts, [])
    snapshot.performance = calculate_historical_performance(years)[::-1]
    return snapshot


def respond(context, refs, statement="The observed price was stable.", summary=None):
    provider = Mock(spec=LLMProvider)

    def complete(messages, schema, *, prompt_revision):
        return schema.model_validate(
            {
                "summary": summary or statement,
                "selected_metrics": [refs[0]],
                "claims": [
                    {
                        "kind": "interpretation",
                        "statement": statement,
                        "metric_refs": refs,
                        "evidence_ids": [],
                    }
                ],
            }
        )

    provider.complete_structured.side_effect = complete
    result = MarketAgent(provider).run(AnalysisRequest(subject="AAPL", context=context))
    provider.complete_structured.assert_called_once()
    assert len(provider.method_calls) == 1
    call = provider.complete_structured.call_args
    messages, schema = call.args
    assert call.kwargs["prompt_revision"] == "uc1_system@v1+market_analysis@v1"
    payload = json.loads(messages[1].content.split("AnalysisContext:\n")[1])
    return result, payload, schema.model_json_schema()


def test_market_selection_and_mixed_claim(context):
    result, payload, schema = respond(context, ["m02", "m03", "m08", "m09"])
    assert result.status == "complete" and not result.limitations
    assert payload["ticker"] == "AAPL" and payload["exchange"] == "Nasdaq"
    assert payload["company"] == context.company.name and not payload["issues"]
    entries = payload["metrics"]
    assert list(entries) == [f"m{i:02}" for i in range(1, 16)]
    assert schema["properties"]["selected_metrics"]["items"]["enum"] == list(entries)
    assert schema["$defs"]["ClaimStatement"]["properties"]["metric_refs"]["items"]["enum"] == list(
        entries
    )
    assert entries["m01"]["close"] == "352.27" and entries["m01"]["session_date"] == "2026-12-09"
    assert entries["m02"]["period_start"] == "2026-11-09"
    assert entries["m03"]["period_start"] == "2026-09-09"
    assert entries["m02"]["period_end"] == entries["m03"]["period_end"] == "2026-12-09"
    assert entries["m08"]["metric"] == "annual_pe"
    assert entries["m08"]["session_date"] == entries["m01"]["session_date"]
    for name, count in (
        ("revenue_growth_yoy", 2),
        ("net_income_change", 2),
        ("operating_margin", 3),
    ):
        dates = [v["period_end"] for v in entries.values() if v["metric"] == name]
        assert dates == ["2024-09-28", "2023-09-30", "2022-09-30"][:count]
    for excluded in ("capital_expenditure", "net_profit_margin", "inputs", "evidence", "points"):
        assert excluded not in json.dumps(payload)
    month, quarter, pe, growth, prose = result.claims
    assert all(c.verification == "verified" for c in result.claims[:-1])
    assert month.result is context.market_indicators[0]
    assert month.evidence_ids == quarter.evidence_ids == [month.result.evidence.evidence_id]
    assert prose.verification == "unchecked"
    assert prose.evidence_ids == list(
        dict.fromkeys(month.evidence_ids + pe.evidence_ids + growth.evidence_ids)
    )
    assert MarketFinding.model_validate_json(result.model_dump_json()) == result


def test_price_without_pe_and_partial_history(context):
    context.annual_pe.status = "unavailable"
    context.annual_pe.value = None
    context.annual_pe.reason = "Split history unavailable."
    context.market_indicators = context.market_indicators[:2]
    context.issues.append(DataIssue(component="market", code="stale_price", message="Old close."))
    result, payload, _ = respond(context, ["m02", "m03"])
    assert result.status == "partial" and result.claims[-1].verification == "unchecked"
    assert payload["metrics"]["m04"]["reason"] == context.annual_pe.reason
    assert [i["code"] for i in payload["issues"]] == ["stale_price"]


def test_valuation_without_history(context):
    context.market_indicators = []
    result, _, _ = respond(context, ["m02", "m03"], "Flat revenue tempers the earnings multiple.")
    assert result.status == "partial" and result.limitations
    assert result.claims[0].result is context.annual_pe
    assert result.claims[-1].verification == "unchecked"


def test_unavailable_horizons_retain_reasons(context):
    for item in context.market_indicators[1:]:
        item.status, item.value, item.reason = "unavailable", None, "Insufficient history."
    result, payload, _ = respond(context, ["m02"])
    assert result.status == "partial" and result.claims[0].verification == "verified"
    assert payload["metrics"]["m03"]["reason"] == "Insufficient history."
    assert payload["metrics"]["m03"]["status"] == "unavailable"


def test_no_eligible_evidence_skips_provider(context):
    provider = Mock(spec=LLMProvider)
    context.market_indicators = []
    context.performance = []
    for snapshot in (None, context):
        result = MarketAgent(provider).run(AnalysisRequest(subject="AAPL", context=snapshot))
        assert result.status == "unavailable" and not result.claims
    assert not provider.method_calls


@pytest.mark.parametrize("reference", ["m99", "revenue", "price_return_1m"])
def test_invented_and_canonical_keys_are_rejected(context, reference):
    if reference != "m99":
        reference = next(
            k for k in metric_lookup(context, include_market=True) if f":{reference}:" in k
        )
    result, _, _ = respond(context, ["m02", reference])
    assert result.status == "partial"
    assert result.claims[-1].verification == "unverified"
    assert result.claims[-1].statement not in result.summary


@pytest.mark.parametrize("summary", ["Returns reached 99%.", "The shares are definitely cheap."])
def test_uncited_summary_is_withheld(context, summary):
    result, _, _ = respond(context, ["m02"], summary=summary)
    assert result.status == "partial" and summary not in result.summary


def test_model_figures_do_not_replace_python_facts(context):
    result, _, _ = respond(context, ["m02"], "The price rose 99%.")
    assert result.status == "partial" and "99" not in result.summary
    assert result.claims[0].result.value == 0
    assert result.claims[-1].verification == "unverified"


def test_provider_failure_propagates(context):
    provider = Mock(spec=LLMProvider)
    provider.complete_structured.side_effect = LLMUnavailable("timeout", "Timed out.")
    with pytest.raises(LLMUnavailable) as error:
        MarketAgent(provider).run(AnalysisRequest(subject="AAPL", context=context))
    assert error.value.code == "timeout"
    provider.complete_structured.assert_called_once()
