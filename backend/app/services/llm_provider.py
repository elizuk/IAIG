"""Vendor-neutral language-model interface and OpenAI adapter.

Startup does not require an API key. Completions use the OpenAI Responses API
when ``LLM_PROVIDER=openai``.
"""

import json
import logging
import re
from typing import Protocol

import httpx
from pydantic import BaseModel, ValidationError

from app.config import get_settings

logger = logging.getLogger(__name__)

OPENAI_RESPONSES_URL = "https://api.openai.com/v1/responses"
DEFAULT_OPENAI_MODEL = "gpt-6.2-sol"
OPENAI_TIMEOUT_SECONDS = 30.0
OPENAI_MAX_OUTPUT_TOKENS = 4096
OPENAI_REASONING_EFFORT = "medium"
_SCHEMA_NAME = re.compile(r"[^A-Za-z0-9_-]+")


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

    def complete_structured[T: BaseModel](
        self,
        messages: list[ChatMessage],
        schema: type[T],
        *,
        model: str | None = None,
        prompt_revision: str | None = None,
    ) -> T:
        """Return a completion validated against the supplied Pydantic schema."""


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

    def complete_structured[T: BaseModel](
        self,
        messages: list[ChatMessage],
        schema: type[T],
        *,
        model: str | None = None,
        prompt_revision: str | None = None,
    ) -> T:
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

    def complete_structured[T: BaseModel](
        self,
        messages: list[ChatMessage],
        schema: type[T],
        *,
        model: str | None = None,
        prompt_revision: str | None = None,
    ) -> T:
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
        resolved_model, payload = self._request(messages, model=model)
        content = _response_text(payload)
        _log_completion(resolved_model, prompt_revision)
        return LLMResult(
            content=content,
            provider="openai",
            model=resolved_model,
            prompt_revision=prompt_revision,
        )

    def complete_structured[T: BaseModel](
        self,
        messages: list[ChatMessage],
        schema: type[T],
        *,
        model: str | None = None,
        prompt_revision: str | None = None,
    ) -> T:
        resolved_model, payload = self._request(
            messages,
            model=model,
            text_format=_json_schema_format(schema),
        )
        content = _response_text(payload)
        try:
            parsed = schema.model_validate(json.loads(content))
        except (json.JSONDecodeError, ValidationError, TypeError, ValueError) as exc:
            _llm_unavailable(
                "invalid_structured_output",
                "OpenAI returned a completion that does not match the required schema.",
                exc,
            )
        _log_completion(resolved_model, prompt_revision)
        return parsed

    def _request(
        self,
        messages: list[ChatMessage],
        *,
        model: str | None,
        text_format: dict | None = None,
    ) -> tuple[str, dict]:
        if not self._api_key:
            _llm_unavailable("missing_api_key", "OpenAI API key is missing.")

        resolved_model = (model or self._model).strip() or DEFAULT_OPENAI_MODEL
        body: dict = {
            "model": resolved_model,
            "input": [message.model_dump() for message in messages],
            "store": False,
            "max_output_tokens": OPENAI_MAX_OUTPUT_TOKENS,
            "reasoning": {"effort": OPENAI_REASONING_EFFORT},
        }
        if text_format is not None:
            body["text"] = {"format": text_format}

        try:
            response = httpx.post(
                OPENAI_RESPONSES_URL,
                headers={"Authorization": f"Bearer {self._api_key}"},
                json=body,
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

        if not isinstance(payload, dict):
            _llm_unavailable("invalid_response", "OpenAI returned invalid completion data.")
        _raise_for_response_status(payload)
        return resolved_model, payload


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


def _log_completion(model: str, prompt_revision: str | None) -> None:
    logger.info(
        "OpenAI completion finished model=%s prompt_revision=%s",
        model,
        prompt_revision or "none",
    )


def _raise_for_response_status(payload: dict) -> None:
    if _has_refusal(payload):
        _llm_unavailable("refused", "OpenAI refused to complete the request.")

    status = payload.get("status")
    if status == "incomplete":
        _llm_unavailable("incomplete", "OpenAI returned an incomplete completion.")
    if status == "failed":
        _llm_unavailable("provider_error", "OpenAI could not complete the request.")


def _has_refusal(payload: dict) -> bool:
    output = payload.get("output")
    if not isinstance(output, list):
        return False
    for item in output:
        if not isinstance(item, dict) or item.get("type") != "message":
            continue
        content = item.get("content")
        if not isinstance(content, list):
            continue
        for part in content:
            if isinstance(part, dict) and part.get("type") == "refusal":
                return True
    return False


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


def _json_schema_format(schema: type[BaseModel]) -> dict:
    name = _SCHEMA_NAME.sub("_", schema.__name__).strip("_") or "response"
    return {
        "type": "json_schema",
        "name": name[:64],
        "strict": True,
        "schema": _strict_json_schema(schema.model_json_schema()),
    }


def _strict_json_schema(node: object) -> object:
    if isinstance(node, list):
        return [_strict_json_schema(item) for item in node]
    if not isinstance(node, dict):
        return node

    schema = {key: _strict_json_schema(value) for key, value in node.items()}
    if schema.get("type") == "object" or "properties" in schema:
        schema["additionalProperties"] = False
        properties = schema.get("properties")
        if isinstance(properties, dict):
            schema["required"] = list(properties)
    return schema
