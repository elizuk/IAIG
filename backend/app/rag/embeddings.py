"""Bounded OpenAI embedding calls for filing passages."""

import logging
import time
from itertools import batched
from typing import Protocol

import httpx
from pydantic import BaseModel, Field, FiniteFloat

from app.config import get_settings
from app.observations import current_run
from app.tools.http import openai_error_code

logger = logging.getLogger(__name__)
DIMENSIONS = 1536
BATCH_SIZE = 32


class EmbeddingProvider(Protocol):
    provider: str
    model: str

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        """Return one vector per input text in the original order."""


class EmbeddingError(RuntimeError):
    def __init__(self, code: str):
        super().__init__(f"Embedding request failed: {code}")
        self.code = code


class _Row(BaseModel, strict=True):
    index: int
    embedding: list[FiniteFloat] = Field(min_length=DIMENSIONS, max_length=DIMENSIONS)


class _Response(BaseModel):
    data: list[_Row]
    usage: object = None


class OpenAIEmbeddingProvider:
    provider = "openai"

    def __init__(self, api_key: str, model: str):
        self._api_key = api_key.strip()
        self.model = model.strip()

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        if not self._api_key:
            raise EmbeddingError("missing_api_key")
        if not self.model:
            raise EmbeddingError("missing_model")
        if any(not text.strip() for text in texts):
            raise EmbeddingError("empty_text")
        vectors = []
        for batch in batched(texts, BATCH_SIZE):
            vectors.extend(self._embed_batch(list(batch)))
        return vectors

    def _embed_batch(self, texts: list[str]) -> list[list[float]]:
        started = time.perf_counter()
        if trace := current_run.get():
            trace.embedding_tokens.append(None)
        try:
            response = httpx.post(
                "https://api.openai.com/v1/embeddings",
                headers={"Authorization": f"Bearer {self._api_key}"},
                json={
                    "model": self.model,
                    "input": texts,
                    "dimensions": DIMENSIONS,
                    "encoding_format": "float",
                },
                timeout=30.0,
            )
            response.raise_for_status()
            parsed = _Response.model_validate_json(response.content)
            if trace and isinstance(parsed.usage, dict):
                tokens = parsed.usage.get("total_tokens", parsed.usage.get("prompt_tokens"))
                if type(tokens) is int and tokens >= 0:
                    trace.embedding_tokens[-1] = tokens
            rows = parsed.data
            rows.sort(key=lambda row: row.index)
            if [row.index for row in rows] != list(range(len(texts))):
                raise ValueError
        except httpx.TimeoutException:
            code = "timeout"
        except httpx.HTTPStatusError as exc:
            code = openai_error_code(exc.response)
        except httpx.HTTPError:
            code = "connection_error"
        except ValueError:
            code = "invalid_response"
        else:
            logger.info(
                "Embedding completed model=%s inputs=%d latency_ms=%d",
                self.model,
                len(texts),
                (time.perf_counter() - started) * 1000,
            )
            return [row.embedding for row in rows]

        logger.warning(
            "Embedding failed code=%s model=%s inputs=%d latency_ms=%d",
            code,
            self.model,
            len(texts),
            (time.perf_counter() - started) * 1000,
        )
        raise EmbeddingError(code)


def get_embedding_provider() -> EmbeddingProvider:
    settings = get_settings()
    if settings.embedding_provider.strip().lower() != "openai":
        raise EmbeddingError("configure_openai_provider")
    return OpenAIEmbeddingProvider(settings.llm_api_key, settings.embedding_model)
