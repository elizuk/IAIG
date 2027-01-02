"""Compiled workflow with real analytical agents and offline provider responses."""

import json
from functools import partial
from threading import Barrier, BrokenBarrierError
from unittest.mock import Mock

import httpx
import pytest

from app.models.schemas import FundamentalFinding, MarketFinding, RiskAnalysis, RiskFinding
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
        return httpx.Response(200, json=payload, request=httpx.Request("POST", url))

    monkeypatch.setattr(httpx, "post", post)
    return calls


@pytest.mark.parametrize("with_filing", [True, False], ids=["filing", "metrics-only"])
def test_parallel_agents_join_once(
    monkeypatch, request_data, local_index, parallel_responses, with_filing
):
    context = request_data.context
    document = DOCUMENT.model_copy(deep=True) if with_filing else None
    before = context.model_copy(deep=True)
    service = Mock()
    service.gather_with_document.return_value = context, document
    monkeypatch.setattr(workflow, "get_company_snapshot_service", lambda: service)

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

    service.gather_with_document.assert_called_once_with("AAPL", include_market_history=True)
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
