"""Interpret a single snapshot with bounded, validated tool calls."""

import logging

from app.models.schemas import (
    AnalysisContext,
    AnalysisRequest,
    FundamentalAnalysis,
    FundamentalFinding,
)
from app.prompts import load_prompt, render_prompt
from app.services.claim_verification import verify_claims
from app.services.llm_provider import (
    ChatMessage,
    LLMProvider,
    LLMUnavailable,
    ToolCall,
    get_llm_provider,
)
from app.tools.financial_tools import (
    FINANCIAL_INDICATOR_TOOL,
    MAX_TOOL_CALLS,
    execute_financial_tool,
)


logger = logging.getLogger(__name__)


def _tool_output(context: AnalysisContext, call: ToolCall) -> dict:
    return {
        "type": "function_call_output",
        "call_id": call.call_id,
        "output": execute_financial_tool(context, call.name, call.arguments),
    }


class FundamentalAgent:
    """Interpret one company's fundamentals from the shared analysis context."""

    def __init__(self, provider: LLMProvider | None = None) -> None:
        self._provider = provider

    def run(self, request: AnalysisRequest) -> FundamentalFinding:
        if request.context is None:
            return FundamentalFinding(
                subject=request.subject,
                summary="Fundamental analysis needs the shared analysis context.",
                status="insufficient_data",
            )

        system = load_prompt("uc1_system")
        task = render_prompt("fundamental_analysis", subject=request.subject)
        provider = self._provider or get_llm_provider()
        prompt_revision = f"{system.revision_id}+{task.revision_id}"
        # Full indicator inputs and formulas remain available on demand.
        compact = {"__all__": {"formula", "inputs"}}
        snapshot = request.context.model_dump_json(
            exclude={
                "performance": compact,
                "financial_health": compact,
                "cash_flow": compact,
                "annual_pe": {"formula", "inputs", "price"},
            }
        )
        input_items: list[dict] = [
            ChatMessage(role="system", content=system.text).model_dump(),
            ChatMessage(
                role="user",
                content=f"{task.text}\n\nAnalysisContext:\n{snapshot}",
            ).model_dump(),
        ]

        tool_calls = 0
        while True:
            turn = provider.complete_turn(
                input_items,
                tools=[FINANCIAL_INDICATOR_TOOL],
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
            if tool_calls > MAX_TOOL_CALLS:
                logger.warning(
                    "Fundamental analysis failed code=tool_limit model=%s prompt_revision=%s latency_ms=%s",
                    turn.model,
                    prompt_revision,
                    turn.latency_ms,
                )
                raise LLMUnavailable(
                    "tool_limit", "Fundamental analysis exceeded the tool-call limit."
                )
            input_items.extend(turn.output_items)
            input_items.extend(_tool_output(request.context, call) for call in turn.tool_calls)

        claims = verify_claims(request.context, analysis.claims)
        supported = any(claim.verification == "verified" for claim in claims)
        unsupported = any(claim.verification == "unverified" for claim in claims)
        if not supported:
            summary = (
                "Assessment withheld because no factual claim passed the numerical evidence checks."
            )
        elif unsupported:
            summary = (
                "Model summary withheld because some claims lack support. Review individual claims."
            )
        else:
            summary = f"Model summary (not independently verified)\n{analysis.summary}"
        partial = request.context.issues or unsupported or not supported
        return FundamentalFinding(
            subject=request.subject,
            summary=summary,
            status="partial" if partial else "complete",
            claims=claims,
        )
