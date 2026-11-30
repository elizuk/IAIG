"""Vendor-neutral language-model interface.

No provider is selected. Startup does not require an API key. A later
adapter can call an external API or a local runtime such as Ollama.
"""

from typing import Protocol

from pydantic import BaseModel

from app.config import get_settings


class ChatMessage(BaseModel):
    role: str
    content: str


class LLMResult(BaseModel):
    content: str
    provider: str
    model: str


class LLMProvider(Protocol):
    """Completion interface used by agents and workflows."""

    def complete(self, messages: list[ChatMessage], *, model: str | None = None) -> LLMResult:
        """Return a model completion for the given messages."""


class UnconfiguredLLMProvider:
    """Stand-in used when ``LLM_PROVIDER`` is empty."""

    def complete(self, messages: list[ChatMessage], *, model: str | None = None) -> LLMResult:
        raise RuntimeError(
            "No LLM provider is configured. Set LLM_PROVIDER before requesting a completion."
        )


class PendingLLMProvider:
    """Named provider that does not yet have an adapter."""

    def __init__(self, provider_name: str) -> None:
        self.provider_name = provider_name

    def complete(self, messages: list[ChatMessage], *, model: str | None = None) -> LLMResult:
        raise NotImplementedError(
            f"LLM provider '{self.provider_name}' has no adapter yet. "
            "Add one for an external API or a local runtime such as Ollama."
        )


def get_llm_provider() -> LLMProvider:
    """Return the configured provider without contacting a model service."""
    provider_name = get_settings().llm_provider.strip()
    if not provider_name:
        return UnconfiguredLLMProvider()
    return PendingLLMProvider(provider_name)
