"""Interpret a single snapshot with bounded, validated tool calls."""

import json
import logging
import time

from app.models.schemas import (
    AnalysisContext,
    AnalysisRequest,
    FundamentalAnalysis,
    FundamentalFinding,
)
from app.prompts import load_prompt, render_prompt
from app.services.claim_verification import has_figures, metric_lookup, verify_claims
from app.services.llm_provider import (
    ChatMessage,
    LLMProvider,
    LLMUnavailable,
    ToolCall,
    get_llm_provider,
)
from app.tools.document_search import DOCUMENT_TOOL, MAX_RAG_CALLS, MAX_SEARCHES, DocumentSearch
from app.tools.financial_tools import (
    FINANCIAL_INDICATOR_TOOL,
    MAX_TOOL_CALLS,
    execute_financial_tool,
)
from app.tools.sec_edgar import FilingDocument


logger = logging.getLogger(__name__)


def _tool_output(context: AnalysisContext, call: ToolCall, search: DocumentSearch | None) -> dict:
    started = time.perf_counter()
    if search and call.name == DOCUMENT_TOOL["name"]:
        output = search.execute(call.arguments)
    else:
        output = execute_financial_tool(context, call.name, call.arguments)
    logger.info(
        "Fundamental tool finished name=%s latency_ms=%d",
        call.name
        if call.name in (FINANCIAL_INDICATOR_TOOL["name"], DOCUMENT_TOOL["name"])
        else "unknown",
        (time.perf_counter() - started) * 1000,
    )
    return {
        "type": "function_call_output",
        "call_id": call.call_id,
        "output": output,
    }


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
        limit = MAX_RAG_CALLS if rag else MAX_TOOL_CALLS
        task = render_prompt("fundamental_analysis", subject=request.subject, limit=limit)
        provider = self._provider or get_llm_provider()
        prompt_revision = f"{system.revision_id}+{task.revision_id}"
        tools = [FINANCIAL_INDICATOR_TOOL]
        search = DocumentSearch(request.context, document) if rag else None
        if search:
            instructions = render_prompt("fundamental_rag", searches=MAX_SEARCHES)
            task.text += "\n\n" + instructions.text
            prompt_revision += "+" + instructions.revision_id
            tools.append(DOCUMENT_TOOL)
        metrics = metric_lookup(request.context)
        snapshot = request.context.model_dump(
            mode="json", include={"listing", "issues", "gathered_at"}
        )
        # Formulas, inputs and source metadata remain available through the tool.
        snapshot["metrics"] = {
            key: item.model_dump(
                mode="json",
                exclude_none=True,
                include={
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
            for key, item in metrics.items()
        }
        input_items: list[dict] = [
            ChatMessage(role="system", content=system.text).model_dump(),
            ChatMessage(
                role="user",
                content=f"{task.text}\n\nAnalysisContext:\n{json.dumps(snapshot)}",
            ).model_dump(),
        ]

        tool_calls = 0
        while True:
            turn = provider.complete_turn(
                input_items,
                tools=tools,
                schema=FundamentalAnalysis,
                prompt_revision=prompt_revision,
            )
            if not turn.tool_calls:
                if not isinstance(turn.parsed, FundamentalAnalysis):
                    raise LLMUnavailable(
                        "invalid_structured_output", "Invalid fundamental analysis."
                    )
                analysis = turn.parsed
                break
            tool_calls += len(turn.tool_calls)
            if tool_calls > limit:
                logger.warning(
                    "Fundamental analysis failed code=tool_limit model=%s prompt_revision=%s latency_ms=%s",
                    turn.model,
                    prompt_revision,
                    turn.latency_ms,
                )
                if search:
                    search.report.limitations.append("tool_limit")
                    return FundamentalFinding(
                        subject=request.subject,
                        status="partial",
                        summary="Assessment withheld because the tool-call limit was exceeded.",
                        retrieval=search.report,
                    )
                raise LLMUnavailable(
                    "tool_limit", "Fundamental analysis exceeded the tool-call limit."
                )
            input_items.extend(turn.output_items)
            input_items.extend(
                _tool_output(request.context, call, search) for call in turn.tool_calls
            )

        report = search.report if search else None
        claims = verify_claims(metrics, analysis, report.sources if report else None)
        if report and not report.limitations:
            ids = {source.evidence_id for source in report.sources}
            if not report.calls:
                report.limitations.append("not_searched")
            elif not any(
                ids.intersection(c.evidence_ids) and c.verification != "unverified" for c in claims
            ):
                report.limitations.append("no_document_citations")
        supported = any(claim.verification == "verified" for claim in claims)
        unsupported = any(claim.verification == "unverified" for claim in claims)
        unsafe_summary = has_figures(analysis.summary)
        if not supported:
            summary = "Assessment withheld because no supported financial result was selected."
        elif unsupported or unsafe_summary:
            summary = "Model summary withheld due to unsupported claims or figures. Review individual claims."
        elif report and report.limitations:
            summary = "Model summary withheld because document coverage is incomplete. Review individual claims."
        else:
            summary = f"Model summary (not independently verified)\n{analysis.summary}"
        partial = (
            request.context.issues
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
            retrieval=report,
        )
