"""Fundamental agent.

Assess reported facts, calculated indicators and data-quality issues from one
AnalysisContext. Calculations stay in Python. The model interprets the supplied
snapshot and must not invent figures.
"""

import json

from app.models.schemas import (
    AnalysisRequest,
    FundamentalAnalysis,
    FundamentalFinding,
)
from app.prompts import load_prompt, render_prompt
from app.services.llm_provider import ChatMessage, LLMProvider, get_llm_provider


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
        analysis = provider.complete_structured(
            [
                ChatMessage(role="system", content=system.text),
                ChatMessage(
                    role="user",
                    content=(
                        f"{task.text}\n\nAnalysisContext:\n"
                        f"{json.dumps(request.context.model_dump(mode='json'), indent=2)}"
                    ),
                ),
            ],
            FundamentalAnalysis,
            prompt_revision=f"{system.revision_id}+{task.revision_id}",
        )
        status = "partial" if request.context.issues else "complete"
        return FundamentalFinding(
            subject=request.subject,
            summary=analysis.summary,
            status=status,
            claims=analysis.claims,
        )
