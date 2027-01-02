"""Run-local observations. Only compact execution counts belong in graph state."""

from collections import Counter
from contextvars import ContextVar
from dataclasses import dataclass, field


@dataclass
class AgentExecution:
    status: str
    duration_seconds: float
    model_calls: int
    tool_calls: dict[str, int]
    input_tokens: int | None
    output_tokens: int | None
    embedding_calls: int
    embedding_tokens: int | None
    failure: str | None


def _tokens(values: list[int | None]) -> int | None:
    if not values or None in values:
        return None
    return sum(values)


@dataclass
class Observations:
    filing: dict | None = None
    completions: list[dict] = field(default_factory=list)
    embedding_tokens: list[int | None] = field(default_factory=list)
    tools: list[dict] = field(default_factory=list)
    searches: list[dict] = field(default_factory=list)
    document_citations: list[dict] = field(default_factory=list)

    def execution(self, status: str, duration: float, failure: str | None) -> AgentExecution:
        return AgentExecution(
            status=status,
            duration_seconds=duration,
            model_calls=len(self.completions),
            tool_calls=dict(Counter(tool["name"] for tool in self.tools)),
            input_tokens=_tokens([c["usage"].get("input_tokens") for c in self.completions]),
            output_tokens=_tokens([c["usage"].get("output_tokens") for c in self.completions]),
            embedding_calls=len(self.embedding_tokens),
            embedding_tokens=_tokens(self.embedding_tokens),
            failure=failure,
        )


current_run: ContextVar[Observations | None] = ContextVar("current_run", default=None)
