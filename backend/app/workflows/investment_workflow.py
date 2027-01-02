"""Acquire one snapshot for parallel analysis, then review and decide."""

from collections.abc import Callable
from operator import or_
from time import perf_counter
from typing import Annotated, Literal, TypedDict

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
from app.observations import AgentExecution, Observations, current_run
from app.services.company_snapshot import get_company_snapshot_service
from app.services.llm_provider import LLMNotConfigured, LLMNotSupported, LLMUnavailable
from app.tools.sec_edgar import FilingDocument


class InvestmentState(TypedDict, total=False):
    """Analytical nodes write disjoint findings and execution entries keyed by agent."""

    subject: str
    context: AnalysisContext
    document: FilingDocument | None
    fundamental: FundamentalFinding
    market: MarketFinding
    risk: RiskFinding
    executions: Annotated[dict[str, AgentExecution], or_]
    analysis_status: Literal["complete", "partial", "unavailable", "failed"]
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


def _failure_category(error: LLMUnavailable | LLMNotConfigured | LLMNotSupported) -> str:
    if not isinstance(error, LLMUnavailable) or error.code in {
        "missing_api_key",
        "invalid_api_key",
        "model_unavailable",
    }:
        return "configuration"
    if error.code in {"invalid_response", "invalid_structured_output", "incomplete", "tool_limit"}:
        return "invalid_output"
    if error.code in {"timeout", "rate_limited", "refused"}:
        return error.code
    return "provider_error"


def _analytical_node(
    name: str,
    node: Callable[[InvestmentState], InvestmentState],
    finding_type: type[FundamentalFinding | MarketFinding | RiskFinding],
):
    def execute(state: InvestmentState) -> InvestmentState:
        trace = Observations()
        failure = None
        start = perf_counter()
        with current_run.set(trace):
            try:
                update = node(state)
            except (LLMUnavailable, LLMNotConfigured, LLMNotSupported) as exc:
                failure = _failure_category(exc)
                reason = f"Model execution failed ({failure}). No analysis was returned."
                update = {
                    name: finding_type(
                        subject=state["subject"],
                        status="failed",
                        summary=reason,
                        limitations=[reason],
                    )
                }
        finding = update[name]
        if not isinstance(finding, finding_type) or finding.agent != name:
            raise TypeError(f"Unexpected finding for {name}")
        update["executions"] = {
            name: trace.execution(finding.status, perf_counter() - start, failure)
        }
        return update

    return execute


def run_reviewer(state: InvestmentState) -> InvestmentState:
    findings = [state["fundamental"], state["market"], state["risk"]]
    statuses = {finding.status for finding in findings}
    if statuses == {"failed"}:
        status = "failed"
    elif statuses == {"complete"}:
        status = "complete"
    # Partial Risk requires a usable interpretation, possibly with filing evidence alone.
    # Fundamental and Market can return partial findings with no supported facts.
    elif (
        "complete" in statuses
        or state["risk"].status == "partial"
        or any(
            c.verification == "verified"
            for f in findings
            if f.status == "partial"
            for c in f.claims
        )
    ):
        status = "partial"
    else:
        status = "unavailable"
    return {"analysis_status": status, "review": ReviewerAgent().run(_request(state), findings)}


def run_decision(state: InvestmentState) -> InvestmentState:
    return {"decision": DecisionAgent().run(_request(state), state["review"])}


def build_investment_workflow() -> CompiledStateGraph:
    """Join all three analytical branches before invoking the reviewer once."""
    graph = StateGraph(InvestmentState)
    graph.add_node("acquire", acquire)
    graph.add_node("reviewer", run_reviewer)
    graph.add_node("decision", run_decision)

    graph.add_edge(START, "acquire")
    branches = {
        "fundamental": (run_fundamental, FundamentalFinding),
        "market": (run_market, MarketFinding),
        "risk": (run_risk, RiskFinding),
    }
    for branch, (node, finding_type) in branches.items():
        graph.add_node(branch, _analytical_node(branch, node, finding_type))
        graph.add_edge("acquire", branch)
    graph.add_edge(list(branches), "reviewer")
    graph.add_edge("reviewer", "decision")
    graph.add_edge("decision", END)
    # Four supersteps plus LangGraph's termination check.
    return graph.compile().with_config(recursion_limit=5)


def run_investment_workflow(subject: str) -> InvestmentState:
    """Run acquisition and analysis with the configured providers."""
    workflow = build_investment_workflow()
    return workflow.invoke({"subject": subject})
