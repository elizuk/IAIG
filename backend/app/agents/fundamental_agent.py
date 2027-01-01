"""Interpret a single snapshot with bounded, validated tool calls."""

import json
import logging
import time

from pydantic import Field, create_model

from app.models.schemas import (
    AnalysisContext,
    AnalysisRequest,
    AnnualPE,
    Claim,
    ClaimStatement,
    ClosingPrice,
    FinancialFact,
    FinancialIndicator,
    FundamentalAnalysis,
    FundamentalFinding,
)
from app.observations import current_run
from app.prompts import load_prompt, render_prompt
from app.services.claim_verification import has_figures, metric_lookup, verify_claims
from app.services.llm_provider import (
    ChatMessage,
    LLMProvider,
    LLMUnavailable,
    ToolCall,
    get_llm_provider,
)
from app.tools.document_search import DOCUMENT_TOOL, MAX_SEARCHES, DocumentSearch
from app.tools.financial_tools import (
    FINANCIAL_INDICATOR_TOOL,
    MAX_TOOL_CALLS,
    execute_financial_tool,
)
from app.tools.sec_edgar import FilingDocument


logger = logging.getLogger(__name__)


def _analysis_schema(aliases: list[str]) -> type[FundamentalAnalysis]:
    # Constrain generation, but keep per-reference rejection for nonconforming responses.
    constraint = {"items": {"type": "string", "enum": aliases}} if aliases else {"maxItems": 0}
    refs = (list[str], Field(json_schema_extra=constraint))
    statement = create_model("ClaimStatement", __base__=ClaimStatement, metric_refs=refs)
    return create_model(
        "FundamentalAnalysis",
        __base__=FundamentalAnalysis,
        selected_metrics=refs,
        claims=(list[statement], ...),
    )


def _tool_output(
    context: AnalysisContext, call: ToolCall, search: DocumentSearch | None, limited: bool
) -> dict:
    started = time.perf_counter()
    name = (
        call.name
        if call.name in (FINANCIAL_INDICATOR_TOOL["name"], DOCUMENT_TOOL["name"])
        else "unknown"
    )
    if limited:
        output = json.dumps({"error": "tool_limit"})
        logger.warning("Fundamental tool rejected name=%s code=tool_limit", name)
    elif search and search.document and call.name == DOCUMENT_TOOL["name"]:
        output = search.execute(call.arguments)
    else:
        output = execute_financial_tool(context, call.name, call.arguments)
    if trace := current_run.get():
        result = json.loads(output)
        trace.tools.append(
            {
                "name": name,
                "error": result.get("error"),
                "status": result.get("status"),
            }
        )
    logger.info(
        "Fundamental tool finished name=%s latency_ms=%d",
        name,
        (time.perf_counter() - started) * 1000,
    )
    return {
        "type": "function_call_output",
        "call_id": call.call_id,
        "output": output,
    }


def _fallback_summary(verified: list[Claim]) -> str:
    groups = (
        ("revenue_growth_yoy", "net_income_change", "operating_income_change", "revenue"),
        ("operating_margin", "net_profit_margin", "net_income", "operating_income"),
        ("free_cash_flow", "free_cash_flow_margin", "operating_cash_flow"),
        ("annual_pe",),
        ("current_ratio", "debt_to_equity", "net_debt", "total_debt"),
    )
    statements = []
    for group in groups:
        candidates = [
            c
            for c in verified
            if isinstance(c.result, (FinancialFact, FinancialIndicator))
            and c.result.metric in group
        ]
        if candidates:
            latest = max(
                candidates, key=lambda c: (c.result.period_end, -group.index(c.result.metric))
            )
            statements.append(latest.statement)
    return "Model summary withheld. Deterministic fallback from verified results.\n" + " ".join(
        statements[:4] or [verified[0].statement]
    )


class FundamentalAgent:
    """Interpret one company's fundamentals from the shared analysis context."""

    def __init__(self, provider: LLMProvider | None = None) -> None:
        self._provider = provider

    def run(
        self, request: AnalysisRequest, *, rag: bool = False, document: FilingDocument | None = None
    ) -> FundamentalFinding:
        if request.context is None:
            return FundamentalFinding(
                subject=request.subject,
                summary="Fundamental analysis needs the shared analysis context.",
                status="insufficient_data",
            )

        system = load_prompt("uc1_system")
        task = render_prompt("fundamental_analysis", subject=request.subject, limit=MAX_TOOL_CALLS)
        provider = self._provider or get_llm_provider()
        prompt_revision = f"{system.revision_id}+{task.revision_id}"
        tools = [FINANCIAL_INDICATOR_TOOL]
        remaining = {FINANCIAL_INDICATOR_TOOL["name"]: MAX_TOOL_CALLS}
        search = DocumentSearch(request.context, document) if rag else None
        require_search = bool(search and search.document)
        if require_search:
            instructions = render_prompt("fundamental_rag", searches=MAX_SEARCHES)
            task.text += "\n\n" + instructions.text
            prompt_revision += "+" + instructions.revision_id
            tools.append(DOCUMENT_TOOL)
            remaining[DOCUMENT_TOOL["name"]] = MAX_SEARCHES
        metrics = metric_lookup(request.context)
        aliases = {f"m{i:02}": ref for i, ref in enumerate(metrics, 1)}
        schema = _analysis_schema(list(aliases))
        snapshot = request.context.model_dump(
            mode="json", include={"listing", "issues", "gathered_at"}
        )
        # Formulas, inputs and source metadata remain available through the tool.
        snapshot["metrics"] = {}
        for alias, ref in aliases.items():
            item = metrics[ref]
            entry = item.model_dump(
                mode="json",
                exclude_none=True,
                include={
                    "metric",
                    "period_end",
                    "comparison_period_end",
                    "report_date",
                    "session_date",
                    "value",
                    "unit",
                    "close",
                    "currency",
                    "fiscal_year",
                    "period_start",
                    "comparison_period_start",
                    "status",
                    "reason",
                },
            )
            entry.setdefault("status", "available")
            if isinstance(item, ClosingPrice):
                entry["metric"] = "close"
            if isinstance(item, AnnualPE) and item.price:
                entry["session_date"] = item.price.session_date.isoformat()
            snapshot["metrics"][alias] = entry
        input_items: list[dict] = [
            ChatMessage(role="system", content=system.text).model_dump(),
            ChatMessage(
                role="user",
                content=f"{task.text}\n\nAnalysisContext:\n{json.dumps(snapshot)}",
            ).model_dump(),
        ]

        # Even unknown or repeatedly rejected requests cannot extend the turn budget.
        max_tool_turns = sum(remaining.values())
        limited = False
        for index in range(max_tool_turns + 1):
            available = [tool for tool in tools if remaining[tool["name"]]]
            if index == max_tool_turns:
                available = []
            turn = provider.complete_turn(
                input_items,
                tools=available or None,
                required_tool=DOCUMENT_TOOL["name"] if index == 0 and require_search else None,
                schema=schema,
                prompt_revision=prompt_revision,
            )
            if not turn.tool_calls:
                if not isinstance(turn.parsed, FundamentalAnalysis):
                    raise LLMUnavailable(
                        "invalid_structured_output", "Invalid fundamental analysis."
                    )
                analysis = turn.parsed.model_copy(deep=True)
                break
            if not available:
                raise LLMUnavailable("tool_limit", "Expected a final answer without tool calls.")
            input_items.extend(turn.output_items)
            for call in turn.tool_calls:
                rejected = remaining.get(call.name) == 0
                if rejected:
                    limited = True
                elif call.name in remaining:
                    remaining[call.name] -= 1
                input_items.append(_tool_output(request.context, call, search, rejected))

        def resolve(ref: str) -> str:
            # Unknown input must never pass through as a valid canonical key.
            return aliases.get(ref, f"invalid:{ref}" if ref in metrics else ref)

        analysis.selected_metrics = [resolve(ref) for ref in analysis.selected_metrics]
        for claim in analysis.claims:
            claim.metric_refs = [resolve(ref) for ref in claim.metric_refs]

        report = search.report if search else None
        if trace := current_run.get():
            trace.document_citations = [
                {"statement": claim.statement, "ids": claim.evidence_ids}
                for claim in analysis.claims
                if claim.evidence_ids
            ]
        claims, limitations = verify_claims(
            metrics,
            analysis,
            report.sources if report else None,
            document_year=search.fiscal_year if search else None,
        )
        if limited:
            limitations.append("tool_limit")
        if report and not report.limitations:
            ids = {source.evidence_id for source in report.sources}
            if not report.calls:
                report.limitations.append("not_searched")
            elif not any(
                ids.intersection(c.evidence_ids) and c.verification != "unverified" for c in claims
            ):
                report.limitations.append("no_document_citations")
        supported = [claim for claim in claims if claim.verification == "verified"]
        unsupported = any(claim.verification == "unverified" for claim in claims)
        unsafe_summary = has_figures(analysis.summary)
        if not supported:
            summary = "Assessment withheld because no supported financial result was selected."
        elif unsupported or unsafe_summary:
            summary = _fallback_summary(supported)
        elif report and report.limitations:
            summary = "Model summary withheld because document coverage is incomplete. Review individual claims."
        else:
            summary = f"Model summary (not independently verified)\n{analysis.summary}"
        partial = (
            request.context.issues
            or limitations
            or unsupported
            or unsafe_summary
            or not supported
            or (report and report.limitations)
        )
        return FundamentalFinding(
            subject=request.subject,
            summary=summary,
            status="partial" if partial else "complete",
            claims=claims,
            limitations=limitations,
            retrieval=report,
        )
