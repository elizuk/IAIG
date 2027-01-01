"""Plain LLM baseline. The model sees only the company name or ticker."""

from pydantic import BaseModel

from app.prompts import load_prompt, render_prompt
from app.services.llm_provider import ChatMessage, LLMProvider, get_llm_provider


class PlainAnalysisResult(BaseModel):
    """Unstructured baseline answer for later comparison."""

    mode: str = "plain"
    subject: str
    prompt_revision: str
    content: str


def run_plain_analysis(
    subject: str,
    provider: LLMProvider | None = None,
) -> PlainAnalysisResult:
    """Ask the model for a UC1 assessment without a snapshot, tools or retrieval."""
    system = load_prompt("plain_system")
    task = render_prompt("plain_analysis", subject=subject)
    prompt_revision = f"{system.revision_id}+{task.revision_id}"
    result = (provider or get_llm_provider()).complete(
        [
            ChatMessage(role="system", content=system.text),
            ChatMessage(role="user", content=task.text),
        ],
        prompt_revision=prompt_revision,
    )
    return PlainAnalysisResult(
        subject=subject,
        prompt_revision=prompt_revision,
        content=result.content,
    )
