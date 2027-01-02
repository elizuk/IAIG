"""Standalone Risk execution with fixed model turns, recorded data and local retrieval."""

import json
from unittest.mock import Mock

import pytest

from app import cli
from app.agents.risk_agent import RiskAgent
from app.models.schemas import AnalysisRequest, RiskAnalysis, RiskFinding
from app.observations import Observations, current_run
from app.rag.retriever import QdrantRetriever, RetrievalError
from app.services.financial_calculator import calculate_financial_health
from app.services.llm_provider import LLMProvider, LLMTurn, LLMUnavailable, ToolCall
from app.tools.document_search import DOCUMENT_TOOL
from tests.test_company_snapshot import (
    history as history,
    snapshot_api as snapshot_api,
    valuation as valuation,
)
from tests.test_financial_facts import (
    balance_sheet as balance_sheet,
    complete_balances as complete_balances,
)
from tests.test_fundamental_rag import local_index as local_index
from tests.test_market_agent import context as context
from tests.test_retriever import DOCUMENT
from tests.test_risk_verification import risk, statement


@pytest.fixture
def request_data(context, complete_balances):
    context.financial_health = calculate_financial_health(*complete_balances)
    # Older capex is unrelated to the latest cash-flow indicators.
    context.issues[0].period_end = context.performance[0].period_end
    return AnalysisRequest(subject="AAPL", context=context)


def search(*queries):
    calls = [
        ToolCall(name=DOCUMENT_TOOL["name"], call_id=f"{i}-{q}", arguments=json.dumps({"query": q}))
        for i, q in enumerate(queries)
    ]
    return LLMTurn(
        tool_calls=calls,
        output_items=[
            {"type": "reasoning", "id": "saved"},
            *[dict(c.model_dump(), type="function_call") for c in calls],
        ],
    )


def answer(*risks):
    return LLMTurn(parsed=RiskAnalysis(risks=list(risks)))


def provider_for(*turns):
    provider = Mock(spec=LLMProvider)
    provider.complete_turn.side_effect = turns
    return provider


def payload(provider):
    items = provider.complete_turn.call_args_list[0].args[0]
    return json.loads(items[1]["content"].split("AnalysisContext:\n")[1])


def mixed_answer(items, *, schema, **kwargs):
    rows = json.loads(items[-1]["output"])["passages"]
    assert len(rows) == 3
    doc = next(row["evidence_id"] for row in rows if "Supply disruptions" in row["text"])
    exposure = statement("m03", ids=[doc], text="Supply interruptions expose operating margins.")
    scenario = statement(ids=[doc], kind="scenario", text="If supply stops, production could fall.")
    return LLMTurn(parsed=schema(risks=[risk(exposure, scenario, "business")]))


def test_complete_risk_and_bounded_snapshot(request_data, local_index):
    provider = Mock(spec=LLMProvider)
    first, second = search("Supply"), search("Costs")

    def complete(items, **kwargs):
        if len(items) == 2:
            return first
        if items[-1]["call_id"] == first.tool_calls[0].call_id:
            return second
        return mixed_answer(items, **kwargs)

    provider.complete_turn.side_effect = complete
    trace = Observations()
    token = current_run.set(trace)
    try:
        result = RiskAgent(provider).run(request_data, document=DOCUMENT)
    finally:
        current_run.reset(token)
    assert result.status == "complete" and not result.limitations
    assert result.retrieval.calls == 2 and result.retrieval.version
    assert len(local_index[0]) == 1
    assert result.claims[0].result.metric == "operating_margin"
    assert result.claims[0].verification == "verified"
    (item,) = result.risks
    assert item.scenario.verification == item.interpretation.verification == "unchecked"
    assert (
        item.interpretation.evidence_ids
        == item.scenario.evidence_ids + result.claims[0].evidence_ids
    )
    assert len(trace.tools) == len(trace.searches) == len(trace.document_citations) == 2

    calls = provider.complete_turn.call_args_list
    assert len(calls) == 3
    assert [c.kwargs["tools"] for c in calls] == [[DOCUMENT_TOOL], [DOCUMENT_TOOL], None]
    assert [c.kwargs["required_tool"] for c in calls] == [DOCUMENT_TOOL["name"], None, None]
    assert all(c.kwargs["prompt_revision"] == "uc1_system@v1+risk_analysis@v2" for c in calls)
    replay = calls[-1].args[0][2:]
    for turn in (first, second):
        assert replay[:2] == turn.output_items
        assert replay[2]["call_id"] == turn.tool_calls[0].call_id
        replay = replay[3:]

    data = payload(provider)
    assert data["company"]["cik"] == "0000320193" and data["listing"]["ticker"] == "AAPL"
    assert data["gathered_at"] and not data["issues"]
    assert set(data) == {"company", "listing", "gathered_at", "issues", "metrics"}
    metrics = data["metrics"]
    assert list(metrics) == [f"m{i:02}" for i in range(1, 17)]
    entries = list(metrics.values())
    assert [e["metric"] for e in entries] == (
        ["revenue_growth_yoy"] * 2
        + ["operating_margin"] * 3
        + ["net_income_change"] * 2
        + [
            "free_cash_flow",
            "free_cash_flow_margin",
            "current_ratio",
            "debt_to_equity",
            "net_debt",
            "annual_pe",
            "annualized_volatility_1y",
            "max_drawdown_1y",
            "drawdown_from_52w_high",
        ]
    )
    for group in (entries[:2], entries[2:5], entries[5:7]):
        assert [e["period_end"] for e in group] == ["2024-09-28", "2023-09-30", "2022-09-30"][
            : len(group)
        ]
    assert all(e["status"] == "available" and e["unit"] and "inputs" not in e for e in entries)


def test_quantitative_only_and_rejected_claims(request_data):
    bad = risk(statement("m17", text="Unsupported."))
    good = risk(statement("m03"), statement("m03", kind="scenario", text="A 20% loss."))
    last = risk(statement("m16", text="Below the 52-week high."), category="market")
    provider = provider_for(answer(bad, good, last))
    result = RiskAgent(provider).run(request_data)
    provider.complete_turn.assert_called_once()
    assert provider.complete_turn.call_args.kwargs["tools"] is None
    assert result.status == "partial" and result.retrieval.limitations == ["filing_unavailable"]
    assert [r.interpretation.verification for r in result.risks] == [
        "unverified",
        "unchecked",
        "unchecked",
    ]
    assert result.risks[1].scenario.verification == "unchecked"
    assert "Review quantity in risk 2 scenario." in result.limitations
    assert (
        result.summary == "Model interpretation (unchecked)\n" + good["interpretation"]["statement"]
    )


def clear_metrics(context):
    context.performance = []
    context.cash_flow = []
    context.annual_pe = None
    context.financial_health = []
    context.market_indicators = []


def test_missing_context_or_evidence_skips_provider(request_data):
    provider = Mock(spec=LLMProvider)
    clear_metrics(request_data.context)
    agent = RiskAgent(provider)
    missing = agent.run(AnalysisRequest(subject="AAPL"), document=DOCUMENT)
    empty = agent.run(request_data)
    assert missing.status == empty.status == "unavailable" and missing.summary != empty.summary
    assert not provider.method_calls


def test_document_only(request_data, local_index):
    clear_metrics(request_data.context)

    def complete(items, *, schema, **kwargs):
        if len(items) == 2:
            return search("Supply")
        doc = json.loads(items[-1]["output"])["passages"][0]["evidence_id"]
        return LLMTurn(parsed=schema(risks=[risk(statement(ids=[doc]), category="business")]))

    provider = Mock(spec=LLMProvider)
    provider.complete_turn.side_effect = complete
    result = RiskAgent(provider).run(request_data, document=DOCUMENT)
    assert not payload(provider)["metrics"] and not result.claims
    assert result.status == "partial" and result.risks[0].interpretation.verification == "unchecked"
    assert result.retrieval.calls == 1 and not result.retrieval.limitations


def test_gaps_preserved_without_selection(context):
    context.cash_flow = []
    context.market_indicators = []
    provider = provider_for(answer(risk(statement("m03"))))
    result = RiskAgent(provider).run(AnalysisRequest(subject="AAPL", context=context))
    assert result.status == "partial"
    gaps = " ".join(result.limitations)
    assert all(
        name in gaps for name in ("debt_to_equity", "net_debt", "free_cash_flow", "max_drawdown_1y")
    )
    debt = next(e for e in payload(provider)["metrics"].values() if e["metric"] == "net_debt")
    assert debt["status"] == "unavailable" and debt["reason"] in gaps


@pytest.mark.parametrize("risks", [[], [risk(statement("m99"))]])
def test_abstain_without_usable_risk(request_data, risks):
    result = RiskAgent(provider_for(answer(*risks))).run(request_data)
    assert result.status == "unavailable" and "does not establish safety" in result.summary


@pytest.mark.parametrize("query,code", [(" supply ", "duplicate_query"), ("", "invalid_arguments")])
def test_search_attempts_and_excess_calls(request_data, local_index, query, code):
    batch = search("Supply", query, "Third")
    provider = provider_for(batch, answer(risk(statement("m03"))))
    result = RiskAgent(provider).run(request_data, document=DOCUMENT)
    items = provider.complete_turn.call_args.args[0][-3:]
    assert [item["call_id"] for item in items] == [call.call_id for call in batch.tool_calls]
    assert code in items[1]["output"] and "tool_limit" in items[2]["output"]
    assert result.retrieval.calls == 2 and "tool_limit" in result.retrieval.limitations
    assert provider.complete_turn.call_args.kwargs["tools"] is None
    assert len(local_index[1]) == 2


def test_final_turn_rejects_tools(request_data, local_index):
    provider = provider_for(search("Supply"), search("Costs"), search("Unexpected"))
    with pytest.raises(LLMUnavailable, match="final answer"):
        RiskAgent(provider).run(request_data, document=DOCUMENT)
    assert provider.complete_turn.call_count == 3 and len(local_index[1]) == 3


def test_unknown_tool_cannot_extend_budget_or_access_financial_tools(request_data):
    unknown = search("ignored")
    unknown.tool_calls[0].name = "get_financial_indicator"
    provider = provider_for(unknown, unknown, answer(risk(statement("m03"))))
    result = RiskAgent(provider).run(request_data, document=DOCUMENT)
    assert provider.complete_turn.call_count == 3
    assert provider.complete_turn.call_args.kwargs["tools"] is None
    assert result.retrieval.calls == 0 and result.retrieval.limitations == ["unknown_tool"]
    assert result.status == "partial"


def test_evidence_without_sources_is_not_offered_as_available(request_data):
    context = request_data.context
    margin = next(i for i in context.performance if i.metric == "operating_margin")
    clear_metrics(context)
    context.performance = [margin.model_copy(update={"inputs": []})]
    provider = Mock(spec=LLMProvider)
    result = RiskAgent(provider).run(request_data)
    assert result.status == "unavailable" and not provider.method_calls
    assert any("Insufficient source evidence" in gap for gap in result.limitations)


@pytest.mark.parametrize(
    "code", ["no_matches", "qdrant_error", "filing_unavailable", "no_document_citations"]
)
def test_incomplete_retrieval_retains_metrics(request_data, local_index, monkeypatch, code):
    document = DOCUMENT.model_copy(deep=True)
    calls = [search("Supply")]
    if code == "filing_unavailable":
        document.filing.cik = "0000000001"
        calls = []
    elif code == "no_matches":
        monkeypatch.setattr(QdrantRetriever, "search", Mock(return_value=[]))
    elif code == "qdrant_error":
        monkeypatch.setattr(QdrantRetriever, "search", Mock(side_effect=RetrievalError(code)))
    provider = provider_for(*calls, answer(risk(statement("m03"))))
    result = RiskAgent(provider).run(request_data, document=document)
    assert result.retrieval.limitations == [code]
    assert result.status == "partial" and result.claims[0].verification == "verified"
    assert len(local_index[0]) == len(calls)


def test_cli(request_data, local_index, monkeypatch, capsys):
    service = Mock()
    service.gather_with_document.return_value = (request_data.context, DOCUMENT)
    request_data.context.issues.clear()
    monkeypatch.setattr(cli, "get_company_snapshot_service", lambda: service)
    provider = Mock(spec=LLMProvider)
    provider.complete_turn.side_effect = lambda items, **kw: (
        search("Supply") if len(items) == 2 else mixed_answer(items, **kw)
    )
    monkeypatch.setattr("app.agents.risk_agent.get_llm_provider", lambda: provider)
    assert cli.main(["AAPL", "--risk"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert (
        set(data) == {"context", "risk"}
        and RiskFinding.model_validate(data["risk"]).status == "complete"
    )
    service.gather_with_document.assert_called_once_with("AAPL", include_market_history=True)
    service.gather.assert_not_called()
    provider.complete_turn.side_effect = LLMUnavailable("timeout", "Timed out.")
    assert cli.main(["AAPL", "--risk"]) == 1
    assert json.loads(capsys.readouterr().out)["error"] == "timeout"
    with pytest.raises(SystemExit):
        cli.main(["AAPL", "--risk", "--market"])


@pytest.mark.parametrize("alternative", [True, False])
def test_summary_skips_warned_risks(request_data, alternative):
    items = [risk(statement("m03", text="Margin could drop 15%."))]
    if alternative:
        items.append(risk(statement("m16", text="Below the 52-week high."), category="market"))
    result = RiskAgent(provider_for(answer(*items))).run(request_data)
    assert result.status == "partial" and "15%" not in result.summary
    assert result.risks[0].interpretation.verification == "unchecked"
    assert result.limitations == ["Review quantity in risk 1 interpretation."]
    assert ("52-week high" if alternative else "withheld") in result.summary
