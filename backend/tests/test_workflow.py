"""Workflow scaffold tests. No Docker services or API keys required."""

import pytest

from app.agents import (
    DecisionAgent,
    FundamentalAgent,
    MarketAgent,
    ReviewerAgent,
    RiskAgent,
)
from app.config import get_settings
from app.models.schemas import AnalysisRequest
from app.rag.retriever import QdrantRetriever
from app.services.llm_provider import UnconfiguredLLMProvider, get_llm_provider
from app.workflows.investment_workflow import run_investment_workflow


def test_parallel_workflow_returns_placeholder_findings():
    state = run_investment_workflow("AAPL")

    assert state["subject"] == "AAPL"
    assert state["fundamental"]["agent"] == "fundamental"
    assert state["market"]["agent"] == "market"
    assert state["risk"]["agent"] == "risk"
    assert state["review"]["sources"] == ["fundamental", "market", "risk"]
    assert state["decision"]["outcome"] == "undecided"
    assert state["decision"]["status"] == "placeholder"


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
    with pytest.raises(NotImplementedError):
        retriever.search([0.1, 0.2])
    get_settings.cache_clear()
