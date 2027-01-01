"""Load versioned prompt templates stored beside this module."""

from pathlib import Path

from pydantic import BaseModel

PROMPT_DIR = Path(__file__).resolve().parent
ACTIVE_PROMPTS = {
    "uc1_system": 1,
    "plain_system": 1,
    "plain_analysis": 2,
    "fundamental_analysis": 9,
    "market_analysis": 3,
    "risk_analysis": 2,
    "fundamental_rag": 5,
}


class PromptTemplate(BaseModel):
    """One repository prompt revision."""

    prompt_id: str
    revision: int
    text: str

    @property
    def revision_id(self) -> str:
        return f"{self.prompt_id}@v{self.revision}"


def load_prompt(prompt_id: str, revision: int | None = None) -> PromptTemplate:
    """Return the active revision of a prompt, or an explicit revision."""
    resolved_revision = ACTIVE_PROMPTS.get(prompt_id) if revision is None else revision
    if resolved_revision is None:
        raise KeyError(f"Unknown prompt '{prompt_id}'.")

    path = PROMPT_DIR / f"{prompt_id}.v{resolved_revision}.md"
    if not path.is_file():
        raise FileNotFoundError(f"Prompt revision {prompt_id}@v{resolved_revision} is missing.")
    return PromptTemplate(
        prompt_id=prompt_id,
        revision=resolved_revision,
        text=path.read_text(encoding="utf-8").strip(),
    )


def render_prompt(prompt_id: str, /, **values: str) -> PromptTemplate:
    """Fill a prompt revision with the supplied values."""
    template = load_prompt(prompt_id)
    try:
        text = template.text.format(**values)
    except KeyError as exc:
        raise KeyError(f"Prompt {template.revision_id} is missing {exc}.") from exc
    return template.model_copy(update={"text": text})
