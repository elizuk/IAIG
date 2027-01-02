"""Acquire one snapshot for parallel analysis, then review and decide."""

from typing import TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph

from app.agents.decision_agent import DecisionAgent
from app.agents.fundamental_agent import FundamentalAgent
from app.agents.market_agent import MarketAgent
from app.agents.reviewer_agent import ReviewerAgent
from app.agents.risk_agent import RiskAgent
from app.models.schemas import (
    AnalysisContext,
    AnalysisRequest,
    DecisionFinding,
    FundamentalFinding,
    MarketFinding,
    ReviewFinding,
    RiskFinding,
)
from app.services.company_snapshot import get_company_snapshot_service
from app.tools.sec_edgar import FilingDocument


class InvestmentState(TypedDict, total=False):
    """Agents read the shared context and document and write only their own findings."""

    subject: str
    context: AnalysisContext
    document: FilingDocument | None
    fundamental: FundamentalFinding
    market: MarketFinding
    risk: RiskFinding
    review: ReviewFinding
    decision: DecisionFinding


def acquire(state: InvestmentState) -> InvestmentState:
    context, document = get_company_snapshot_service().gather_with_document(
        state["subject"], include_market_history=True
    )
    return {"context": context, "document": document}


def _request(state: InvestmentState) -> AnalysisRequest:
    return AnalysisRequest(subject=state["subject"], context=state["context"])


def run_fundamental(state: InvestmentState) -> InvestmentState:
    return {"fundamental": FundamentalAgent().run(_request(state))}


def run_market(state: InvestmentState) -> InvestmentState:
    return {"market": MarketAgent().run(_request(state))}


def run_risk(state: InvestmentState) -> InvestmentState:
    return {"risk": RiskAgent().run(_request(state), document=state["document"])}


def run_reviewer(state: InvestmentState) -> InvestmentState:
    findings = [state["fundamental"], state["market"], state["risk"]]
    return {"review": ReviewerAgent().run(_request(state), findings)}


def run_decision(state: InvestmentState) -> InvestmentState:
    return {"decision": DecisionAgent().run(_request(state), state["review"])}


def build_investment_workflow() -> CompiledStateGraph:
    """Join all three analytical branches before invoking the reviewer once."""
    graph = StateGraph(InvestmentState)
    graph.add_node("acquire", acquire)
    graph.add_node("fundamental", run_fundamental)
    graph.add_node("market", run_market)
    graph.add_node("risk", run_risk)
    graph.add_node("reviewer", run_reviewer)
    graph.add_node("decision", run_decision)

    graph.add_edge(START, "acquire")
    branches = ["fundamental", "market", "risk"]
    for branch in branches:
        graph.add_edge("acquire", branch)
    graph.add_edge(branches, "reviewer")
    graph.add_edge("reviewer", "decision")
    graph.add_edge("decision", END)
    return graph.compile()


def run_investment_workflow(subject: str) -> InvestmentState:
    """Run acquisition and analysis with the configured providers."""
    workflow = build_investment_workflow()
    return workflow.invoke({"subject": subject})
