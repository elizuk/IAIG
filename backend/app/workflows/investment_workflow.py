"""LangGraph workflow that coordinates the investment agents.

Fundamental, market, and risk analysis share one state object and run in
parallel. The reviewer waits for all three, then the decision agent runs.
No financial analysis or external calls happen here.
"""

from typing import TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph

from app.agents.decision_agent import DecisionAgent
from app.agents.fundamental_agent import FundamentalAgent
from app.agents.market_agent import MarketAgent
from app.agents.reviewer_agent import ReviewerAgent
from app.agents.risk_agent import RiskAgent
from app.models.schemas import (
    AnalysisRequest,
    FundamentalFinding,
    MarketFinding,
    ReviewFinding,
    RiskFinding,
)


class InvestmentState(TypedDict, total=False):
    """Shared workflow state. Each agent writes its own key."""

    subject: str
    fundamental: dict
    market: dict
    risk: dict
    review: dict
    decision: dict


def _request(state: InvestmentState) -> AnalysisRequest:
    return AnalysisRequest(subject=state["subject"])


def run_fundamental(state: InvestmentState) -> dict:
    finding = FundamentalAgent().run(_request(state))
    return {"fundamental": finding.model_dump()}


def run_market(state: InvestmentState) -> dict:
    finding = MarketAgent().run(_request(state))
    return {"market": finding.model_dump()}


def run_risk(state: InvestmentState) -> dict:
    finding = RiskAgent().run(_request(state))
    return {"risk": finding.model_dump()}


def run_reviewer(state: InvestmentState) -> dict:
    findings = [
        FundamentalFinding.model_validate(state["fundamental"]),
        MarketFinding.model_validate(state["market"]),
        RiskFinding.model_validate(state["risk"]),
    ]
    finding = ReviewerAgent().run(_request(state), findings)
    return {"review": finding.model_dump()}


def run_decision(state: InvestmentState) -> dict:
    review = ReviewFinding.model_validate(state["review"])
    finding = DecisionAgent().run(_request(state), review)
    return {"decision": finding.model_dump()}


def build_investment_workflow() -> CompiledStateGraph:
    """Connect the five agents. The first three branches run concurrently."""
    graph = StateGraph(InvestmentState)
    graph.add_node("fundamental", run_fundamental)
    graph.add_node("market", run_market)
    graph.add_node("risk", run_risk)
    graph.add_node("reviewer", run_reviewer)
    graph.add_node("decision", run_decision)

    graph.add_edge(START, "fundamental")
    graph.add_edge(START, "market")
    graph.add_edge(START, "risk")
    graph.add_edge("fundamental", "reviewer")
    graph.add_edge("market", "reviewer")
    graph.add_edge("risk", "reviewer")
    graph.add_edge("reviewer", "decision")
    graph.add_edge("decision", END)
    return graph.compile()


def run_investment_workflow(subject: str) -> InvestmentState:
    """Execute the placeholder workflow for one subject."""
    workflow = build_investment_workflow()
    return workflow.invoke({"subject": subject})
