"""Compiled workflow with real analytical agents and offline provider responses."""

import json
from functools import partial
from threading import Barrier, BrokenBarrierError
from unittest.mock import Mock

import httpx
import pytest

from app.models.schemas import FundamentalFinding, MarketFinding, RiskAnalysis, RiskFinding
from app.observations import Observations, current_run
from app.services import llm_provider
from app.tools.document_search import DOCUMENT_TOOL
from app.tools.financial_tools import FINANCIAL_INDICATOR_TOOL
from app.workflows import investment_workflow as workflow
from tests.test_market_agent import interpretation
from tests.test_retriever import DOCUMENT
from tests.test_risk_agent import (
    balance_sheet as balance_sheet,
    complete_balances as complete_balances,
    context as context,
    history as history,
    local_index as local_index,
    mixed_answer,
    request_data as request_data,
    search,
    snapshot_api as snapshot_api,
    valuation as valuation,
)
from tests.test_risk_verification import risk, statement


def fundamental_response(items, metrics):
    assert not any(m["metric"] == "price_return_1m" for m in metrics.values())
    metric = "net_profit_margin"
    if len(items) == 2:
        call = {
            "type": "function_call",
            "call_id": "margin",
            "name": FINANCIAL_INDICATOR_TOOL["name"],
            "arguments": json.dumps({"metric": metric}),
        }
        return {"output": [call]}
    assert json.loads(items[-1]["output"])["metric"] == metric
    ref = next(k for k, v in metrics.items() if v["metric"] == metric)
    result = {"summary": "Margin available.", "selected_metrics": [ref], "claims": []}
    return {"output_text": json.dumps(result)}


@pytest.fixture
def parallel_responses(monkeypatch):
    settings = llm_provider.get_settings().model_copy(
        update={"llm_provider": "openai", "llm_api_key": "fixture"}
    )
    monkeypatch.setattr(llm_provider, "get_settings", lambda: settings)
    barrier = Barrier(3, timeout=10)
    calls = {"FundamentalAnalysis": [], "MetricAnalysis": [], "RiskAnalysis": []}

    def post(url, **kwargs):
        body = kwargs["json"]
        name = body["text"]["format"]["name"]
        items = body["input"]
        calls[name].append(body.get("tools"))
        # Only the first turn of each branch participates in the rendezvous.
        if len(calls[name]) == 1:
            try:
                barrier.wait()
            except BrokenBarrierError:
                reached = [k for k, v in calls.items() if v]
                pytest.fail(f"Expected three overlapping analytical calls, reached {reached}")

        metrics = json.loads(items[1]["content"].split("AnalysisContext:\n")[1])["metrics"]
        if name == "FundamentalAnalysis":
            payload = fundamental_response(items, metrics)
        elif name == "MetricAnalysis":
            assert metrics["m02"]["metric"] == "price_return_1m"
            assert metrics["m08"]["metric"] == "annual_pe"
            claim = interpretation(["m02"])
            result = {"summary": claim["statement"], "selected_metrics": ["m02"], "claims": [claim]}
            payload = {"output_text": json.dumps(result)}
        elif "tools" not in body:
            payload = {
                "output_text": RiskAnalysis(risks=[risk(statement("m03"))]).model_dump_json()
            }
        elif len(items) == 2:
            assert body["tool_choice"]["name"] == DOCUMENT_TOOL["name"]
            payload = {"output": search("Supply").output_items}
        else:
            answer = mixed_answer(items, schema=RiskAnalysis)
            payload = {"output_text": answer.parsed.model_dump_json()}
        payload["usage"] = {"input_tokens": len(items), "output_tokens": 1}
        return httpx.Response(200, json=payload, request=httpx.Request("POST", url))

    monkeypatch.setattr(httpx, "post", post)
    return calls


@pytest.fixture
def snapshot_service(monkeypatch, request_data):
    service = Mock()
    service.gather_with_document.return_value = request_data.context, DOCUMENT.model_copy(deep=True)
    monkeypatch.setattr(workflow, "get_company_snapshot_service", lambda: service)
    return service


@pytest.mark.parametrize("with_filing", [True, False], ids=["filing", "metrics-only"])
def test_parallel_agents_join_once(
    monkeypatch, snapshot_service, local_index, parallel_responses, with_filing
):
    context, document = snapshot_service.gather_with_document.return_value
    if not with_filing:
        document = None
        snapshot_service.gather_with_document.return_value = context, document
    before = context.model_copy(deep=True)

    completed = {}
    branches = ["fundamental", "market", "risk"]

    def observe(key, node, state):
        assert state["context"] is context and state["document"] is document
        update = node(state)
        assert list(update) == [key]
        completed[key] = update[key].model_copy(deep=True)
        return update

    for key in branches:
        name = f"run_{key}"
        monkeypatch.setattr(workflow, name, partial(observe, key, getattr(workflow, name)))

    review = workflow.ReviewerAgent.run

    reviews = []

    def check_join(self, request, findings):
        assert request.context is context
        assert set(completed) == set(branches)
        assert findings == [completed[key] for key in branches]
        reviews.append(findings)
        return review(self, request, findings)

    monkeypatch.setattr(workflow.ReviewerAgent, "run", check_join)
    state = workflow.run_investment_workflow("AAPL")

    snapshot_service.gather_with_document.assert_called_once_with(
        "AAPL", include_market_history=True
    )
    assert parallel_responses == {
        "FundamentalAnalysis": [[FINANCIAL_INDICATOR_TOOL]] * 2,
        "MetricAnalysis": [None],
        "RiskAnalysis": [[DOCUMENT_TOOL]] * 2 if with_filing else [None],
    }
    assert local_index[0] == ([document.filing] if with_filing else [])
    assert state["context"] is context and context == before
    assert state["document"] is document and (not with_filing or document == DOCUMENT)
    assert len(reviews) == 1
    assert state["review"].sources == branches
    assert state["decision"].status == "placeholder" and state["decision"].outcome == "undecided"
    assert completed == {key: state[key] for key in branches}
    assert state["analysis_status"] == "partial"
    executions = state["executions"]
    assert set(executions) == set(branches)
    for key, execution in executions.items():
        assert execution.status == state[key].status and execution.failure is None
        assert execution.duration_seconds >= 0
        assert execution.model_calls == execution.output_tokens
    assert executions["fundamental"].input_tokens == 6
    assert executions["market"].input_tokens == 2
    assert executions["risk"].input_tokens == (7 if with_filing else 2)
    check_evidence(state)


def check_evidence(state):
    fundamental, market, risk = state["fundamental"], state["market"], state["risk"]
    assert isinstance(fundamental, FundamentalFinding) and fundamental.retrieval is None
    assert isinstance(market, MarketFinding) and isinstance(risk, RiskFinding)
    assert fundamental.status == market.status == "partial"
    assert market.limitations == [
        "Missing interpretation of market risk characteristics.",
        "Missing interpretation of valuation context.",
    ]
    (margin,) = fundamental.claims
    month, prose = market.claims
    (operating,) = risk.claims
    assert all(c.verification == "verified" for c in (margin, month, operating))
    assert margin.result.metric == "net_profit_margin"
    assert operating.result.metric == "operating_margin"
    for fact in (margin, operating):
        assert fact.evidence_ids == [i.evidence.evidence_id for i in fact.result.inputs]
    assert month.result is state["context"].market_indicators[0]
    assert prose.verification == "unchecked"
    assert prose.evidence_ids == month.evidence_ids == [month.result.evidence.evidence_id]
    (item,) = risk.risks
    assert item.interpretation.verification == "unchecked"
    if state["document"] is None:
        assert risk.status == "partial" and risk.retrieval.limitations == ["filing_unavailable"]
        assert item.interpretation.evidence_ids == operating.evidence_ids
        return
    assert risk.status == "complete" and not risk.limitations
    assert item.scenario.verification == "unchecked"
    source = next(s for s in risk.retrieval.sources if "Item 1A" in s.locator)
    assert source.accession_number == state["document"].filing.accession_number
    assert item.scenario.evidence_ids == [source.evidence_id]
    assert item.interpretation.evidence_ids == [source.evidence_id, *operating.evidence_ids]


@pytest.mark.parametrize(
    "failed",
    [
        {"fundamental"},
        {"market"},
        {"risk"},
        {"fundamental", "risk"},
        {"fundamental", "market", "risk"},
    ],
)
def test_parallel_provider_failures(
    failed, monkeypatch, snapshot_service, local_index, parallel_responses, caplog
):
    reviewer = Mock(wraps=workflow.ReviewerAgent())
    monkeypatch.setattr(workflow, "ReviewerAgent", lambda: reviewer)
    post = httpx.post

    def fail_final_turn(url, **kwargs):
        response = post(url, **kwargs)  # First turns still synchronize at the barrier.
        if "output_text" not in response.json():
            return response
        schema = kwargs["json"]["text"]["format"]["name"]
        if schema == "FundamentalAnalysis" and "fundamental" in failed:
            raise httpx.ReadTimeout("private-detail")
        if schema == "MetricAnalysis" and "market" in failed:
            return httpx.Response(429, text="private-detail", request=response.request)
        if schema == "RiskAnalysis" and "risk" in failed:
            return httpx.Response(
                200, json={"output_text": "private-detail"}, request=response.request
            )
        return response

    monkeypatch.setattr(httpx, "post", fail_final_turn)
    outer = Observations()
    with current_run.set(outer):
        state = workflow.run_investment_workflow("AAPL")
        assert current_run.get() is outer and outer == Observations()
    snapshot_service.gather_with_document.assert_called_once_with(
        "AAPL", include_market_history=True
    )
    reviewer.run.assert_called_once()
    assert state["analysis_status"] == ("failed" if len(failed) == 3 else "partial")
    assert state["decision"].status == "placeholder" and state["decision"].outcome == "undecided"
    assert "private-detail" not in repr(state) + caplog.text
    expected = {
        "fundamental": (FundamentalFinding, "timeout", 2, {"get_financial_indicator": 1}),
        "market": (MarketFinding, "rate_limited", 1, {}),
        "risk": (RiskFinding, "invalid_output", 2, {"search_company_documents": 1}),
    }
    assert reviewer.run.call_args.args[1] == [state[key] for key in expected]
    for key, (kind, error, calls, tools) in expected.items():
        finding, execution = state[key], state["executions"][key]
        assert isinstance(finding, kind) and execution.status == finding.status
        assert execution.model_calls == calls and execution.tool_calls == tools
        if key in failed:
            assert finding.status == "failed" and execution.failure == error
            assert error in finding.summary and finding.limitations and not finding.claims
            assert execution.input_tokens is execution.output_tokens is None
        else:
            assert execution.failure is None and execution.output_tokens == calls
            assert finding.status == ("complete" if key == "risk" else "partial")
            fact = finding.claims[0]
            assert fact.verification == "verified" and fact.evidence_ids
            if key == "risk":
                assert finding.risks[0].scenario.evidence_ids == [
                    s.evidence_id for s in finding.retrieval.sources if "Item 1A" in s.locator
                ]


def test_integrated_call_ceiling(monkeypatch, snapshot_service, local_index, parallel_responses):
    post = httpx.post

    def request_tools_until_exhausted(url, **kwargs):
        body = kwargs["json"]
        if body.get("tools") and len(body["input"]) > 2:
            call = body["input"][-2].copy()
            call["call_id"] = str(len(body["input"]))
            if call["name"] == DOCUMENT_TOOL["name"]:
                call["arguments"] = '{"query":"Costs"}'
            return httpx.Response(200, json={"output": [call]}, request=httpx.Request("POST", url))
        return post(url, **kwargs)

    monkeypatch.setattr(httpx, "post", request_tools_until_exhausted)
    state = workflow.run_investment_workflow("AAPL")
    executions = state["executions"]
    assert {k: v.model_calls for k, v in executions.items()} == {
        "fundamental": 4,
        "market": 1,
        "risk": 3,
    }
    assert executions["fundamental"].tool_calls == {"get_financial_indicator": 3}
    assert executions["risk"].tool_calls == {"search_company_documents": 2}
    assert parallel_responses["FundamentalAnalysis"][-1] is None
    assert parallel_responses["RiskAnalysis"][-1] is None
    assert all(v.failure is None for v in executions.values())
