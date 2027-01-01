"""Optional, run-local observations for offline review. Never log the contents."""

from contextvars import ContextVar
from dataclasses import dataclass, field


@dataclass
class Observations:
    filing: dict | None = None
    completions: list[dict] = field(default_factory=list)
    embedding_tokens: list[int | None] = field(default_factory=list)
    tools: list[dict] = field(default_factory=list)
    searches: list[dict] = field(default_factory=list)
    document_citations: list[dict] = field(default_factory=list)


current_run: ContextVar[Observations | None] = ContextVar("current_run", default=None)
