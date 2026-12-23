"""Embedding generation.

The provider and model come from configuration. Neither is selected here,
and no model is loaded at import time.
"""

from typing import Protocol

from app.config import get_settings


class EmbeddingProvider(Protocol):
    """Turns text into vectors for the retriever."""

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        """Return one vector per input text."""


class UnconfiguredEmbeddingProvider:
    """Stand-in used when ``EMBEDDING_PROVIDER`` is empty."""

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        raise RuntimeError(
            "No embedding provider is configured. Set EMBEDDING_PROVIDER and EMBEDDING_MODEL."
        )


class PendingEmbeddingProvider:
    """Named provider that does not yet load a model."""

    def __init__(self, provider_name: str, model_name: str) -> None:
        self.provider_name = provider_name
        self.model_name = model_name

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        raise NotImplementedError(
            f"Embedding provider '{self.provider_name}' "
            f"(model '{self.model_name or 'unset'}') has no adapter yet."
        )


def get_embedding_provider() -> EmbeddingProvider:
    """Return the configured embedding provider without loading a model."""
    settings = get_settings()
    provider_name = settings.embedding_provider.strip()
    if not provider_name:
        return UnconfiguredEmbeddingProvider()
    return PendingEmbeddingProvider(provider_name, settings.embedding_model.strip())
