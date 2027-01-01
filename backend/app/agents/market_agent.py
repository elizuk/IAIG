"""Interpret a bounded market and valuation snapshot in one structured turn."""

import json
from datetime import date
from typing import get_args

from app.agents.metric_prompt import analysis_schema, metric_entries, resolve_aliases
from app.models.schemas import (
    AnalysisContext,
    AnalysisRequest,
    AnnualPE,
    ClosingPrice,
    FinancialIndicator,
    MarketFinding,
    MarketIndicator,
    MarketMetric,
    MetricAnalysis,
    MetricResult,
)
from app.prompts import load_prompt
from app.services.claim_verification import (
    has_figures,
    metric_lookup,
    metric_sources,
    verify_claims,
)
from app.services.llm_provider import ChatMessage, LLMProvider, get_llm_provider


def _market_metrics(context: AnalysisContext) -> dict[str, MetricResult]:
    lookup = metric_lookup(context, include_market=True)
    offered = {k: v for k, v in lookup.items() if isinstance(v, ClosingPrice)}
    limits = dict.fromkeys(get_args(MarketMetric), 1)
    limits.update(annual_pe=1, revenue_growth_yoy=2, net_income_change=2, operating_margin=3)
    for metric, limit in limits.items():
        candidates = [
            (key, item)
            for key, item in lookup.items()
            if isinstance(item, (MarketIndicator, FinancialIndicator)) and item.metric == metric
        ]
        candidates.sort(key=lambda pair: (pair[1].period_end or date.min, pair[0]), reverse=True)
        offered.update(candidates[:limit])
    return offered


class MarketAgent:
    def __init__(self, provider: LLMProvider | None = None) -> None:
        self._provider = provider

    def run(self, request: AnalysisRequest) -> MarketFinding:
        context = request.context
        metrics = _market_metrics(context) if context else {}
        supported = [item for item in metrics.values() if metric_sources(item)]
        history = [item for item in supported if isinstance(item, MarketIndicator)]
        pe = any(isinstance(item, AnnualPE) for item in supported)
        performance = any(type(item) is FinancialIndicator for item in supported)
        if not context or not (history or (pe and performance)):
            return MarketFinding(
                subject=request.subject,
                status="unavailable",
                summary="Insufficient evidence for market or valuation analysis.",
                limitations=["Need price history or annual P/E with operating performance."],
            )

        issues = [
            issue
            for issue in context.issues
            if issue.component in {"market", "instrument"}
            or issue.code in {"company_facts_unavailable", "stale_annual"}
            or issue.metric in {"revenue", "net_income", "operating_income", "diluted_eps"}
        ]
        aliases = {f"m{i:02}": ref for i, ref in enumerate(metrics, 1)}
        snapshot = {
            "company": context.company.name,
            "ticker": context.listing.ticker,
            "exchange": context.listing.exchange,
            "metrics": metric_entries(metrics, aliases),
            "issues": [i.model_dump(mode="json", exclude_none=True) for i in issues],
        }
        system, task = load_prompt("uc1_system"), load_prompt("market_analysis")
        analysis = (self._provider or get_llm_provider()).complete_structured(
            [
                ChatMessage(role="system", content=system.text),
                ChatMessage(
                    role="user", content=f"{task.text}\n\nAnalysisContext:\n{json.dumps(snapshot)}"
                ),
            ],
            analysis_schema(MetricAnalysis, list(aliases)),
            prompt_revision=f"{system.revision_id}+{task.revision_id}",
        )
        resolve_aliases(analysis, aliases)
        claims, limitations = verify_claims(metrics, analysis)
        limitations.extend(i.message for i in issues)
        if len(history) < len(get_args(MarketMetric)):
            limitations.append("Historical market coverage is incomplete.")
        if not pe:
            reason = context.annual_pe.reason if context.annual_pe else None
            limitations.append(reason or "Annual P/E is unavailable.")
        elif not performance:
            limitations.append("Operating performance is unavailable for valuation context.")

        # A free-standing summary has no references of its own.
        grounded = any(
            claim.kind == "interpretation"
            and claim.verification == "unchecked"
            and claim.statement == analysis.summary
            and any(
                isinstance(metrics[ref], (MarketIndicator, AnnualPE)) for ref in claim.metric_refs
            )
            for claim in claims
        )
        if (
            not grounded
            or has_figures(analysis.summary)
            or any(c.verification == "unverified" for c in claims)
        ):
            summary = "Market summary withheld. Review the individual claims."
            limitations.append(
                "The response contained unsupported claims or an unsupported summary."
            )
        else:
            summary = f"Model interpretation (unchecked)\n{analysis.summary}"
        return MarketFinding(
            subject=request.subject,
            summary=summary,
            status="partial" if limitations else "complete",
            claims=claims,
            limitations=limitations,
        )
