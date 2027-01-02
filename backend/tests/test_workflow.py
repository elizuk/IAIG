"""Workflow tests with fixed acquisition responses and offline analytical branches."""

from functools import partial
from unittest.mock import Mock, call

import httpx
import pytest
from langgraph.errors import GraphRecursionError

from app import cli
from app.agents import (
    DecisionAgent,
    FundamentalAgent,
    MarketAgent,
    ReviewerAgent,
    RiskAgent,
)
from app.config import get_settings
from app.models.schemas import AnalysisRequest, FundamentalFinding, MarketFinding, RiskFinding
from app.observations import Observations, current_run
from app.rag.retriever import QdrantRetriever
from app.services import llm_provider
from app.services.company_snapshot import SnapshotLookupError
from app.services.llm_provider import UnconfiguredLLMProvider, get_llm_provider
from app.workflows import investment_workflow as workflow
from tests.test_company_snapshot import (
    APPLE_FILING,
    history as history,
    snapshot_api as snapshot_api,
    valuation as valuation,
)


@pytest.fixture
def acquisition(monkeypatch, history):
    service = Mock(wraps=cli.get_company_snapshot_service())
    monkeypatch.setattr(workflow, "get_company_snapshot_service", lambda: service)

    def analyze(result, request, *, document=None):
        return result(subject=request.subject, summary="Offline finding.", status="complete")

    for agent, finding in (
        (FundamentalAgent, FundamentalFinding),
        (MarketAgent, MarketFinding),
        (RiskAgent, RiskFinding),
    ):
        monkeypatch.setattr(agent, "run", Mock(side_effect=partial(analyze, finding)))
    return service.gather_with_document


def test_workflow_shares_one_snapshot_before_review(acquisition, history):
    outer = Observations()
    with current_run.set(outer):
        state = workflow.run_investment_workflow("Apple Inc.")
        assert current_run.get() is outer
    assert outer.filing["accession_number"] == state["document"].filing.accession_number
    assert state["analysis_status"] == "complete"

    acquisition.assert_called_once_with("Apple Inc.", include_market_history=True)
    history.assert_called_once()
    context = state["context"]
    assert state["subject"] == "Apple Inc."
    assert context.listing.ticker == "AAPL" and context.market_indicators
    assert state["document"].filing.accession_number == "0000320193-24-000123"
    assert RiskAgent.run.call_args.kwargs["document"] is state["document"]
    for agent in (FundamentalAgent, MarketAgent, RiskAgent):
        agent.run.assert_called_once()
        request = agent.run.call_args.args[0]
        assert request.subject == state["subject"] and request.context is context
    assert isinstance(state["fundamental"], FundamentalFinding)
    assert isinstance(state["market"], MarketFinding)
    assert isinstance(state["risk"], RiskFinding)
    assert state["review"].sources == ["fundamental", "market", "risk"]
    assert state["decision"].outcome == "undecided"
    assert state["decision"].status == "placeholder"


def test_reused_workflow_keeps_partial_inputs_separate(acquisition, snapshot_api, history):
    graph = workflow.build_investment_workflow()

    def observe_risk(request, *, document):
        if document:
            current_run.get().embedding_tokens.extend([10, 4])
        return RiskFinding(subject=request.subject, summary="Offline risk.", status="partial")

    RiskAgent.run.side_effect = observe_risk
    history.return_value = None
    first = graph.invoke({"subject": "AAPL"})
    snapshot_api[2][APPLE_FILING] = httpx.Response(403)
    second = graph.invoke({"subject": "Apple Inc."})

    assert acquisition.call_args_list == [
        call("AAPL", include_market_history=True),
        call("Apple Inc.", include_market_history=True),
    ]
    assert first["context"] is not second["context"]
    assert first["context"].financial_facts and not first["context"].market_indicators
    assert "no_market_history" in {i.code for i in first["context"].issues}
    assert first["document"] is not None and second["document"] is None
    assert RiskAgent.run.call_args.kwargs["document"] is None
    assert not second["context"].financial_facts
    assert second["context"].issues[0].code == "filing_unavailable"
    first_risk = first["executions"]["risk"]
    assert (first_risk.embedding_calls, first_risk.embedding_tokens) == (2, 14)
    assert first["executions"]["fundamental"].embedding_tokens is None
    assert second["executions"]["risk"].embedding_calls == 0
    assert second["executions"]["risk"].embedding_tokens is None
    for key in ("fundamental", "market", "risk", "review", "decision"):
        assert first[key].subject == "AAPL" and second[key].subject == "Apple Inc."


def test_lookup_failure_stops_before_analysis(acquisition):
    with pytest.raises(SnapshotLookupError) as error:
        workflow.run_investment_workflow("ZZZ_TEST")
    assert error.value.code == "unknown_listing"
    acquisition.assert_called_once_with("ZZZ_TEST", include_market_history=True)
    for agent in (FundamentalAgent, MarketAgent, RiskAgent):
        agent.run.assert_not_called()


def test_graph_step_limit(acquisition):
    graph = workflow.build_investment_workflow()
    assert graph.config["recursion_limit"] == 5
    with pytest.raises(GraphRecursionError):
        graph.invoke({"subject": "AAPL"}, config={"recursion_limit": 4})


def test_unexpected_error_is_observable(acquisition):
    MarketAgent.run.side_effect = RuntimeError("implementation error")
    with pytest.raises(RuntimeError, match="implementation error"):
        workflow.run_investment_workflow("AAPL")


def test_empty_partial_does_not_imply_usable_analysis(acquisition):
    for agent, kind, status in (
        (FundamentalAgent, FundamentalFinding, "insufficient_data"),
        (MarketAgent, MarketFinding, "partial"),
        (RiskAgent, RiskFinding, "unavailable"),
    ):
        agent.run.side_effect = None
        agent.run.return_value = kind(subject="AAPL", summary="Withheld", status=status)
    state = workflow.run_investment_workflow("AAPL")
    assert state["analysis_status"] == "unavailable"
    assert state["market"].status == "partial"
    assert state["fundamental"].status == "insufficient_data"


@pytest.mark.parametrize("provider", ["", "unsupported"])
def test_unconfigured_model_and_unavailable_inputs(monkeypatch, snapshot_api, provider):
    settings = get_settings().model_copy(update={"llm_provider": provider})
    monkeypatch.setattr(llm_provider, "get_settings", lambda: settings)
    monkeypatch.setattr(workflow, "get_company_snapshot_service", cli.get_company_snapshot_service)
    snapshot_api[2][APPLE_FILING] = httpx.Response(403)
    state = workflow.run_investment_workflow("AAPL")
    assert state["analysis_status"] == "unavailable"
    assert state["fundamental"].status == "failed"
    assert state["executions"]["fundamental"].failure == "configuration"
    for key in ("market", "risk"):
        assert state[key].status == "unavailable"
        assert state["executions"][key].failure is None
    assert all(m.model_calls == 0 and m.input_tokens is None for m in state["executions"].values())


def test_agents_accept_structured_input():
    request = AnalysisRequest(subject="MSFT")
    fundamental = FundamentalAgent().run(request)
    assert fundamental.status == "insufficient_data"
    market = MarketAgent().run(request)
    risk = RiskAgent().run(request)
    review = ReviewerAgent().run(request, [fundamental, market, risk])
    decision = DecisionAgent().run(request, review)

    assert decision.subject == "MSFT"
    assert review.sources == ["fundamental", "market", "risk"]


def test_llm_provider_does_not_require_an_api_key(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "")
    monkeypatch.setenv("LLM_API_KEY", "")
    get_settings.cache_clear()

    provider = get_llm_provider()

    assert isinstance(provider, UnconfiguredLLMProvider)
    with pytest.raises(RuntimeError):
        provider.complete([])
    get_settings.cache_clear()


def test_retriever_targets_internal_qdrant_hostname(monkeypatch):
    monkeypatch.setenv("QDRANT_URL", "http://qdrant:6333")
    get_settings.cache_clear()

    retriever = QdrantRetriever()

    assert retriever.url == "http://qdrant:6333"
    assert retriever.collection == "documents"
    get_settings.cache_clear()
