"""Fundamental agent.

Assess reported facts, calculated indicators and data-quality issues from one
AnalysisContext. Calculations stay in Python. The model may request one
calculated indicator through a validated tool and must not invent figures.
"""

import json

from pydantic import ValidationError

from app.models.schemas import (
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
    get_llm_provider,
)
from app.tools.financial_tools import (
    FINANCIAL_INDICATOR_TOOL,
    MAX_TOOL_CALLS,
    execute_financial_tool,
)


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
        input_items: list[dict] = [
            ChatMessage(role="system", content=system.text).model_dump(),
            ChatMessage(
                role="user",
                content=(
                    f"{task.text}\n\nAnalysisContext:\n"
                    f"{json.dumps(request.context.model_dump(mode='json'), indent=2)}"
                ),
            ).model_dump(),
        ]

        tool_calls = 0
        analysis: FundamentalAnalysis | None = None
        for _ in range(MAX_TOOL_CALLS + 1):
            turn = provider.complete_turn(
                input_items,
                tools=[FINANCIAL_INDICATOR_TOOL],
                prompt_revision=prompt_revision,
            )
            if turn.tool_calls:
                for call in turn.tool_calls:
                    tool_calls += 1
                    if tool_calls > MAX_TOOL_CALLS:
                        raise LLMUnavailable(
                            "tool_limit",
                            "Fundamental analysis exceeded the tool-call limit.",
                        )
                    result = execute_financial_tool(request.context, call.name, call.arguments)
                    input_items.append(
                        {
                            "type": "function_call",
                            "call_id": call.call_id,
                            "name": call.name,
                            "arguments": call.arguments,
                        }
                    )
                    input_items.append(
                        {
                            "type": "function_call_output",
                            "call_id": call.call_id,
                            "output": result,
                        }
                    )
                continue
            if not turn.content:
                raise LLMUnavailable(
                    "invalid_structured_output",
                    "OpenAI returned a completion that does not match the required schema.",
                )
            try:
                analysis = FundamentalAnalysis.model_validate(json.loads(turn.content))
            except (json.JSONDecodeError, ValidationError, TypeError, ValueError) as exc:
                raise LLMUnavailable(
                    "invalid_structured_output",
                    "OpenAI returned a completion that does not match the required schema.",
                ) from exc
            break

        if analysis is None:
            raise LLMUnavailable(
                "tool_limit",
                "Fundamental analysis exceeded the tool-call limit.",
            )

        claims = verify_claims(request.context, analysis.claims)
        status = "partial" if request.context.issues else "complete"
        if any(claim.verification == "unverified" for claim in claims):
            status = "partial"
        return FundamentalFinding(
            subject=request.subject,
            summary=analysis.summary,
            status=status,
            claims=claims,
        )
