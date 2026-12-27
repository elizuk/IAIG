"""Vendor-neutral language-model interface and OpenAI adapter.

Startup does not require an API key. Completions use the OpenAI Responses API
when ``LLM_PROVIDER=openai``.
"""

import logging
from typing import Protocol

import httpx
from pydantic import BaseModel

from app.config import get_settings

logger = logging.getLogger(__name__)

OPENAI_RESPONSES_URL = "https://api.openai.com/v1/responses"
DEFAULT_OPENAI_MODEL = "gpt-6.2-sol"
OPENAI_TIMEOUT_SECONDS = 30.0


class ChatMessage(BaseModel):
    role: str
    content: str


class LLMResult(BaseModel):
    content: str
    provider: str
    model: str
    prompt_revision: str | None = None


class LLMUnavailable(RuntimeError):
    """The configured model provider could not return a completion."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


class LLMProvider(Protocol):
    """Completion interface used by agents and workflows."""

    def complete(
        self,
        messages: list[ChatMessage],
        *,
        model: str | None = None,
        prompt_revision: str | None = None,
    ) -> LLMResult:
        """Return a model completion for the given messages."""


class UnconfiguredLLMProvider:
    """Stand-in used when ``LLM_PROVIDER`` is empty."""

    def complete(
        self,
        messages: list[ChatMessage],
        *,
        model: str | None = None,
        prompt_revision: str | None = None,
    ) -> LLMResult:
        raise RuntimeError(
            "No LLM provider is configured. Set LLM_PROVIDER before requesting a completion."
        )


class PendingLLMProvider:
    """Named provider that does not yet have an adapter."""

    def __init__(self, provider_name: str) -> None:
        self.provider_name = provider_name

    def complete(
        self,
        messages: list[ChatMessage],
        *,
        model: str | None = None,
        prompt_revision: str | None = None,
    ) -> LLMResult:
        raise NotImplementedError(
            f"LLM provider '{self.provider_name}' has no adapter yet. "
            "Add one for an external API or a local runtime such as Ollama."
        )


class OpenAILLMProvider:
    """Call OpenAI Responses API with the configured API key and model."""

    def __init__(self, api_key: str | None = None, model: str | None = None) -> None:
        settings = get_settings()
        self._api_key = (api_key if api_key is not None else settings.llm_api_key).strip()
        self._model = (model if model is not None else settings.llm_model).strip() or (
            DEFAULT_OPENAI_MODEL
        )

    def complete(
        self,
        messages: list[ChatMessage],
        *,
        model: str | None = None,
        prompt_revision: str | None = None,
    ) -> LLMResult:
        if not self._api_key:
            _llm_unavailable("missing_api_key", "OpenAI API key is missing.")

        resolved_model = (model or self._model).strip() or DEFAULT_OPENAI_MODEL
        try:
            response = httpx.post(
                OPENAI_RESPONSES_URL,
                headers={"Authorization": f"Bearer {self._api_key}"},
                json={
                    "model": resolved_model,
                    "input": [message.model_dump() for message in messages],
                    "store": False,
                },
                timeout=OPENAI_TIMEOUT_SECONDS,
            )
            response.raise_for_status()
            payload = response.json()
        except httpx.TimeoutException as exc:
            _llm_unavailable("timeout", "OpenAI did not respond in time.", exc)
        except httpx.HTTPStatusError as exc:
            status = exc.response.status_code
            if status == 401:
                _llm_unavailable("invalid_api_key", "OpenAI rejected the API key.", exc)
            if status == 429:
                _llm_unavailable("rate_limited", "OpenAI rate limit was reached.", exc)
            _llm_unavailable("provider_error", "OpenAI could not complete the request.", exc)
        except httpx.HTTPError as exc:
            _llm_unavailable("connection_error", "Could not connect to OpenAI.", exc)
        except ValueError as exc:
            _llm_unavailable("invalid_response", "OpenAI returned invalid completion data.", exc)

        content = _response_text(payload)
        logger.info(
            "OpenAI completion finished model=%s prompt_revision=%s",
            resolved_model,
            prompt_revision or "none",
        )
        return LLMResult(
            content=content,
            provider="openai",
            model=resolved_model,
            prompt_revision=prompt_revision,
        )


def get_llm_provider() -> LLMProvider:
    """Return the configured provider without contacting a model service."""
    provider_name = get_settings().llm_provider.strip()
    if not provider_name:
        return UnconfiguredLLMProvider()
    if provider_name.casefold() == "openai":
        return OpenAILLMProvider()
    return PendingLLMProvider(provider_name)


def _llm_unavailable(code: str, message: str, exc: BaseException | None = None) -> None:
    logger.warning("OpenAI request failed code=%s", code)
    if exc is None:
        raise LLMUnavailable(code, message)
    raise LLMUnavailable(code, message) from exc


def _response_text(payload: object) -> str:
    if not isinstance(payload, dict):
        _llm_unavailable("invalid_response", "OpenAI returned invalid completion data.")

    output_text = payload.get("output_text")
    if isinstance(output_text, str) and output_text.strip():
        return output_text

    parts: list[str] = []
    output = payload.get("output")
    if isinstance(output, list):
        for item in output:
            if not isinstance(item, dict) or item.get("type") != "message":
                continue
            content = item.get("content")
            if not isinstance(content, list):
                continue
            for part in content:
                if isinstance(part, dict) and part.get("type") == "output_text":
                    text = part.get("text")
                    if isinstance(text, str):
                        parts.append(text)

    text = "".join(parts).strip()
    if not text:
        _llm_unavailable("invalid_response", "OpenAI returned an empty completion.")
    return text
