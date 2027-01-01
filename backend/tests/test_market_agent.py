"""Standalone Market analysis with fixed acquisition and structured responses."""

import json
from datetime import date
from unittest.mock import Mock

import pytest

from app import cli
from app.agents.market_agent import MarketAgent
from app.models.schemas import AnalysisRequest, DataIssue, MarketFinding, MetricAnalysis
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


def interpretation(refs, statement="The observed price was stable."):
    return {
        "kind": "interpretation",
        "statement": statement,
        "metric_refs": refs,
        "evidence_ids": [],
    }


def respond(
    context,
    refs,
    statement="The observed price was stable.",
    summary=None,
    *,
    extra=(),
    selected=None,
):
    provider = Mock(spec=LLMProvider)

    def complete(messages, schema, *, prompt_revision):
        return schema.model_validate(
            {
                "summary": summary or statement,
                "selected_metrics": selected or [refs[0]],
                "claims": [interpretation(refs, statement), *extra],
            }
        )

    provider.complete_structured.side_effect = complete
    result = MarketAgent(provider).run(AnalysisRequest(subject="AAPL", context=context))
    provider.complete_structured.assert_called_once()
    assert len(provider.method_calls) == 1
    call = provider.complete_structured.call_args
    messages, schema = call.args
    assert call.kwargs["prompt_revision"] == "uc1_system@v1+market_analysis@v3"
    payload = json.loads(messages[1].content.split("AnalysisContext:\n")[1])
    return result, payload, schema.model_json_schema()


def test_market_selection_and_mixed_claim(context):
    result, payload, schema = respond(context, ["m02", "m03", "m05", "m08", "m09"])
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
    month, quarter, volatility, pe, growth, prose = result.claims
    assert volatility.result.metric == "annualized_volatility_1y"
    assert all(c.verification == "verified" for c in result.claims[:-1])
    assert month.result is context.market_indicators[0]
    assert month.evidence_ids == quarter.evidence_ids == [month.result.evidence.evidence_id]
    assert prose.verification == "unchecked"
    assert prose.evidence_ids == list(
        dict.fromkeys(month.evidence_ids + pe.evidence_ids + growth.evidence_ids)
    )
    assert MarketFinding.model_validate_json(result.model_dump_json()) == result


@pytest.mark.parametrize(
    "refs,area",
    [
        (["m05", "m08", "m09"], "price performance"),
        (["m02", "m08", "m11"], "market risk characteristics"),
        (["m03", "m06"], "valuation context"),
        (["m04", "m07", "m08"], "valuation context"),
    ],
)
def test_missing_area_despite_selected_facts(context, refs, area):
    result, _, _ = respond(context, refs, selected=["m02", "m05", "m08", "m09"])
    assert result.status == "partial"
    assert result.limitations == [f"Missing interpretation of {area}."]
    assert result.claims[-1].statement in result.summary


def test_valuation_requires_joint_interpretation(context):
    extra = [
        interpretation(["m13"], "Margins held steady."),
        dict(interpretation(["m08", "m13"]), kind="scenario"),
        interpretation(["m08", "m13"], "The multiple was 99."),
    ]
    result, _, _ = respond(context, ["m02", "m05", "m08"], extra=extra)
    assert result.status == "partial"
    assert "Missing interpretation of valuation context." in result.limitations


def test_separate_interpretations_cover_available_areas(context):
    result, _, _ = respond(
        context,
        ["m04", "m07"],
        extra=[interpretation(["m08", "m13"], "Margins give context to the earnings multiple.")],
    )
    assert result.status == "complete"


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
    assert not any(reason.startswith("Missing interpretation") for reason in result.limitations)


def test_valuation_without_history(context):
    context.market_indicators = []
    result, _, _ = respond(context, ["m02", "m03"], "Flat revenue tempers the earnings multiple.")
    assert result.status == "partial" and result.limitations
    assert result.claims[0].result is context.annual_pe
    assert result.claims[-1].verification == "unchecked"
    assert result.limitations == ["Historical market coverage is incomplete."]


def test_unavailable_horizons_retain_reasons(context):
    for item in context.market_indicators[1:]:
        item.status, item.value, item.reason = "unavailable", None, "Insufficient history."
    result, payload, _ = respond(context, ["m02"])
    assert result.status == "partial" and result.claims[0].verification == "verified"
    assert payload["metrics"]["m03"]["reason"] == "Insufficient history."
    assert payload["metrics"]["m03"]["status"] == "unavailable"
    assert "Missing interpretation of market risk characteristics." not in result.limitations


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


@pytest.mark.parametrize(
    "summary", ["Returns reached 99%.", "The shares are definitely cheap.", "Below a 52-week high."]
)
def test_uncited_summary_is_withheld(context, summary):
    result, _, _ = respond(context, ["m02", "m07"], summary=summary)
    assert result.status == "partial" and summary not in result.summary


def test_model_figures_do_not_replace_python_facts(context):
    result, _, _ = respond(context, ["m02"], "The price rose 99%.")
    assert result.status == "partial" and "99" not in result.summary
    assert result.claims[0].result.value == 0
    assert result.claims[-1].verification == "unverified"


@pytest.mark.parametrize("label", ["52-week high", "52-week closing high", "52-WEEK HIGH"])
def test_high_label_retains_risk_coverage_and_grounded_summary(context, label):
    # Regression fixture based on the recorded NVDA interpretation, with a synthetic summary.
    statement = (
        "Substantial historical volatility coincided with a severe maximum drawdown, "
        f"and the price remains substantially below its {label}."
    )
    result, _, _ = respond(
        context,
        ["m05", "m06", "m07"],
        statement,
        extra=[interpretation(["m02", "m08", "m09"])],
    )
    risk = result.claims[-2]
    assert risk.verification == "unchecked"
    assert risk.evidence_ids == [context.market_indicators[-1].evidence.evidence_id]
    assert result.status == "complete" and statement in result.summary


@pytest.mark.parametrize(
    "ref,text",
    [
        ("m06", "Below the 52-week high."),
        ("m99", "Below the 52-week high."),
        ("m07", "Below the 53-week high."),
        ("m07", "Below the 152-week high."),
        ("m07", "Below the 52-week highs."),
        ("m07", "Down 5% from the 52-week high."),
        ("m07", "At $100, below the 52-week closing high."),
    ],
)
def test_high_label_does_not_authorize_other_numbers_or_references(context, ref, text):
    result, _, _ = respond(context, [ref], text, selected=["m07"])
    assert result.claims[-1].verification == "unverified"
    assert text not in result.summary


@pytest.mark.parametrize("problem", ["unavailable", "unsourced", "ambiguous"])
def test_unsupported_high_cannot_authorize_label(context, problem):
    high = context.market_indicators[-1]
    if problem == "ambiguous":
        context.market_indicators.append(high.model_copy(update={"value": high.value - 1}))
    elif problem == "unsourced":
        high.evidence = None
    else:
        high.status, high.value, high.reason = "unavailable", None, "Missing history."
    result, _, _ = respond(context, ["m07"], "Below the 52-week high.")
    assert result.claims[-1].verification == "unverified"
    assert "withheld" in result.summary


def test_high_label_preserves_fiscal_year_and_summary_rules(context):
    text = "Below the 52-week high despite FY2024 revenue growth."
    result, _, _ = respond(context, ["m07", "m09"], text)
    assert result.claims[-1].verification == "unchecked"
    assert "withheld" in result.summary


def test_provider_failure_propagates(context):
    provider = Mock(spec=LLMProvider)
    provider.complete_structured.side_effect = LLMUnavailable("timeout", "Timed out.")
    with pytest.raises(LLMUnavailable) as error:
        MarketAgent(provider).run(AnalysisRequest(subject="AAPL", context=context))
    assert error.value.code == "timeout"
    provider.complete_structured.assert_called_once()


@pytest.fixture
def market_cli(context, monkeypatch):
    context.issues = []
    service = Mock()
    service.gather.return_value = context
    monkeypatch.setattr(cli, "get_company_snapshot_service", lambda: service)
    monkeypatch.setattr(cli, "FundamentalAgent", Mock(side_effect=AssertionError))
    provider = Mock(spec=LLMProvider)
    monkeypatch.setattr("app.agents.market_agent.get_llm_provider", lambda: provider)
    return service, provider


@pytest.mark.parametrize("complete", [True, False])
def test_market_cli(market_cli, capsys, complete):
    service, provider = market_cli
    claim = interpretation(["m02", "m05", "m08", "m09"] if complete else ["m02"])
    provider.complete_structured.return_value = MetricAnalysis(
        summary=claim["statement"], selected_metrics=[], claims=[claim]
    )
    assert cli.main(["AAPL", "--market"]) == (0 if complete else 1)
    service.gather.assert_called_once_with("AAPL", include_market_history=True)
    service.gather_with_document.assert_not_called()
    provider.complete_structured.assert_called_once()
    payload = json.loads(capsys.readouterr().out)
    assert set(payload) == {"context", "market"}
    assert payload["context"] == service.gather.return_value.model_dump(mode="json")
    finding = MarketFinding.model_validate(payload["market"])
    assert finding.status == ("complete" if complete else "partial")
    assert finding.claims[0].result == service.gather.return_value.market_indicators[0]
    if not complete:
        assert "Missing interpretation of valuation context." in finding.limitations


def test_market_cli_unavailable(market_cli, capsys):
    service, provider = market_cli
    service.gather.return_value.market_indicators = []
    service.gather.return_value.annual_pe = None
    assert cli.main(["AAPL", "--market"]) == 1
    finding = json.loads(capsys.readouterr().out)["market"]
    assert finding["status"] == "unavailable" and finding["limitations"]
    provider.complete_structured.assert_not_called()


def test_market_cli_provider_failure(market_cli, capsys):
    _, provider = market_cli
    provider.complete_structured.side_effect = LLMUnavailable("timeout", "Timed out.")
    assert cli.main(["AAPL", "--market"]) == 1
    assert json.loads(capsys.readouterr().out) == {"error": "timeout", "message": "Timed out."}


@pytest.mark.parametrize(
    "query,code", [("NoSuchTicker", "unknown_listing"), ("Alphabet", "ambiguous_listing")]
)
def test_market_cli_lookup_failure(snapshot_api, capsys, query, code):
    assert cli.main([query, "--market"]) == 2
    result = json.loads(capsys.readouterr().out)
    assert result["error"] == code
    assert bool(result["matches"]) == (code == "ambiguous_listing")
    assert snapshot_api[1] == ["/files/company_tickers_exchange.json"]


@pytest.mark.parametrize(
    "mode", ["--market-history", "--plain", "--fundamental", "--fundamental-rag"]
)
def test_market_cli_exclusive(mode):
    with pytest.raises(SystemExit) as exc:
        cli.main(["AAPL", "--market", mode])
    assert exc.value.code == 2
