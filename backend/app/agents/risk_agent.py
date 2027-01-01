"""Identify company-specific downside exposures from one snapshot and eligible filing."""

import json
from datetime import date

from app.agents.metric_prompt import metric_entries, resolve_aliases, risk_schema
from app.models.schemas import (
    AnalysisContext,
    AnalysisRequest,
    FinancialIndicator,
    MarketIndicator,
    MetricResult,
    RiskAnalysis,
    RiskFinding,
)
from app.observations import current_run
from app.prompts import load_prompt
from app.services.claim_verification import (
    has_quantity,
    metric_lookup,
    metric_sources,
    verify_risks,
)
from app.services.llm_provider import LLMProvider, LLMUnavailable, get_llm_provider
from app.tools.document_search import DOCUMENT_TOOL, MAX_SEARCHES, DocumentSearch
from app.tools.sec_edgar import FilingDocument

_LIMITS = {
    "revenue_growth_yoy": 2,
    "operating_margin": 3,
    "net_income_change": 2,
    "free_cash_flow": 1,
    "free_cash_flow_margin": 1,
    "current_ratio": 1,
    "debt_to_equity": 1,
    "net_debt": 1,
    "annual_pe": 1,
    "annualized_volatility_1y": 1,
    "max_drawdown_1y": 1,
    "drawdown_from_52w_high": 1,
}


def _risk_metrics(context: AnalysisContext) -> dict[str, MetricResult]:
    lookup = metric_lookup(context, include_market=True)
    offered = {}
    for name, limit in _LIMITS.items():
        candidates = [
            (key, item)
            for key, item in lookup.items()
            if isinstance(item, (FinancialIndicator, MarketIndicator)) and item.metric == name
        ]
        candidates.sort(key=lambda pair: (pair[1].period_end or date.min, pair[0]), reverse=True)
        offered.update(candidates[:limit])
    return offered


def _risk_snapshot(
    context: AnalysisContext, metrics: dict[str, MetricResult], aliases: dict[str, str]
) -> tuple[dict, list[str]]:
    missing = _LIMITS.keys() - {item.metric for item in metrics.values()}
    limitations = []
    unavailable: dict[str, set[str]] = {}
    if missing:
        limitations.append(f"Missing indicators: {', '.join(sorted(missing))}.")
    latest = max((i.period_end for i in context.indicators() if i.period_end), default=None)
    issues = [
        issue
        for issue in context.issues
        if issue.component in {"market", "instrument"}
        or issue.code
        in {
            "company_facts_unavailable",
            "stale_annual",
            "ambiguous_filing",
            "nonconsecutive_periods",
        }
        or issue.metric in {"revenue", "net_income", "operating_income"}
        or (
            issue.metric in {"capital_expenditure", "operating_cash_flow", "diluted_eps"}
            and issue.period_end in {latest, None}
        )
    ]
    limitations.extend(i.message for i in issues)
    entries = metric_entries(metrics, aliases)
    for alias, ref in aliases.items():
        if not metric_sources(metrics[ref]):
            entry = entries[alias]
            entry.pop("value", None)
            entry["status"] = "unavailable"
            reason = entry.setdefault("reason", "Insufficient source evidence.")
            unavailable.setdefault(reason, set()).add(entry["metric"])
    limitations.extend(
        f"Unavailable ({', '.join(sorted(names))}). {reason}"
        for reason, names in unavailable.items()
    )
    snapshot = context.model_dump(mode="json", include={"company", "listing", "gathered_at"})
    snapshot["metrics"] = entries
    snapshot["issues"] = [i.model_dump(mode="json", exclude_none=True) for i in issues]
    return snapshot, list(dict.fromkeys(limitations))


def _analyze(provider: LLMProvider, snapshot: dict, search: DocumentSearch) -> RiskAnalysis:
    system, task = load_prompt("uc1_system"), load_prompt("risk_analysis")
    schema = risk_schema(list(snapshot["metrics"]))
    items = [
        {"role": "system", "content": system.text},
        {"role": "user", "content": f"{task.text}\n\nAnalysisContext:\n{json.dumps(snapshot)}"},
    ]
    report = search.report
    for index in range(MAX_SEARCHES + 1):
        # A batch can use both searches. Unknown tools must not extend the turn budget.
        enabled = (
            search.document is not None and index < MAX_SEARCHES and report.calls < MAX_SEARCHES
        )
        turn = provider.complete_turn(
            items,
            schema=schema,
            tools=[DOCUMENT_TOOL] if enabled else None,
            required_tool=DOCUMENT_TOOL["name"] if enabled and index == 0 else None,
            prompt_revision=f"{system.revision_id}+{task.revision_id}",
        )
        if not turn.tool_calls:
            if not isinstance(turn.parsed, RiskAnalysis):
                raise LLMUnavailable("invalid_structured_output", "Invalid risk analysis.")
            return turn.parsed.model_copy(deep=True)
        if not enabled:
            raise LLMUnavailable("tool_limit", "Expected a final answer without tool calls.")
        items.extend(turn.output_items)
        for call in turn.tool_calls:
            known = call.name == DOCUMENT_TOOL["name"]
            if not known or report.calls >= MAX_SEARCHES:
                error = "tool_limit" if known else "unknown_tool"
                if error not in report.limitations:
                    report.limitations.append(error)
                output = json.dumps({"error": error})
            else:
                output = search.execute(call.arguments)
            if trace := current_run.get():
                result = json.loads(output)
                trace.tools.append(
                    {
                        "name": call.name if known else "unknown",
                        "error": result.get("error"),
                        "status": result.get("status"),
                    }
                )
            items.append(
                {"type": "function_call_output", "call_id": call.call_id, "output": output}
            )


class RiskAgent:
    def __init__(self, provider: LLMProvider | None = None) -> None:
        self._provider = provider

    def run(
        self, request: AnalysisRequest, *, document: FilingDocument | None = None
    ) -> RiskFinding:
        context = request.context
        if context is None:
            return RiskFinding(
                subject=request.subject,
                status="unavailable",
                summary="Risk analysis requires the shared analysis context.",
            )

        search = DocumentSearch(context, document)
        report = search.report
        metrics = _risk_metrics(context)
        aliases = {f"m{i:02}": ref for i, ref in enumerate(metrics, 1)}
        snapshot, limitations = _risk_snapshot(context, metrics, aliases)
        supported = any(e["status"] == "available" for e in snapshot["metrics"].values())
        if not supported and not search.document:
            return RiskFinding(
                subject=request.subject,
                status="unavailable",
                summary="No supported risk indicators or eligible filing are available.",
                limitations=limitations,
                retrieval=report,
            )

        analysis = _analyze(self._provider or get_llm_provider(), snapshot, search)
        if trace := current_run.get():
            trace.document_citations = [
                {"statement": c.statement, "ids": c.evidence_ids}
                for c in analysis.statements()
                if c.evidence_ids
            ]
        resolve_aliases(analysis, aliases)
        facts, risks, rejected = verify_risks(metrics, analysis, report.sources)
        limitations.extend(rejected)
        usable = [r for r in risks if r.interpretation.verification == "unchecked"]
        if not report.limitations:
            ids = {source.evidence_id for source in report.sources}
            if not report.calls:
                report.limitations.append("not_searched")
            elif not any(
                ids.intersection(c.evidence_ids)
                for risk in usable
                for c in (risk.interpretation, risk.scenario)
                if c and c.verification == "unchecked"
            ):
                report.limitations.append("no_document_citations")
        if usable:
            texts = (r.interpretation.statement for r in usable)
            lead = next((text for text in texts if not has_quantity(text)), None)
            summary = (
                f"Model interpretation (unchecked)\n{lead}"
                if lead
                else "Risk summary withheld. Review the quantitative statements."
            )
            status = "partial" if limitations or report.limitations else "complete"
        else:
            summary = "No supported risk identified. This does not establish safety."
            status = "unavailable"
        return RiskFinding(
            subject=request.subject,
            status=status,
            summary=summary,
            claims=facts,
            risks=risks,
            limitations=list(dict.fromkeys(limitations)),
            retrieval=report,
        )
