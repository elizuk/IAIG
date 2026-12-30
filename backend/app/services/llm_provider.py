"""Vendor-neutral language-model interface and OpenAI adapter.

Startup does not require an API key. Completions use the OpenAI Responses API
when ``LLM_PROVIDER=openai``.
"""

import json
import logging
import re
import time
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


class TokenUsage(BaseModel):
    """Token counts reported by the model provider, when available."""

    input_tokens: int | None = None
    output_tokens: int | None = None
    reasoning_tokens: int | None = None
    total_tokens: int | None = None


class LLMResult(BaseModel):
    content: str
    provider: str
    model: str
    prompt_revision: str | None = None
    latency_ms: int | None = None
    usage: TokenUsage | None = None


class ToolCall(BaseModel):
    """One function call requested by the model."""

    call_id: str
    name: str
    arguments: str


class LLMTurn(BaseModel):
    """One model turn: either tool calls or a text completion."""

    content: str | None = None
    tool_calls: list[ToolCall] = []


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

    def complete_turn(
        self,
        input_items: list[dict],
        *,
        tools: list[dict] | None = None,
        model: str | None = None,
        prompt_revision: str | None = None,
    ) -> LLMTurn:
        """Return tool calls or text for one Responses API turn."""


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

    def complete_turn(
        self,
        input_items: list[dict],
        *,
        tools: list[dict] | None = None,
        model: str | None = None,
        prompt_revision: str | None = None,
    ) -> LLMTurn:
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

    def complete_turn(
        self,
        input_items: list[dict],
        *,
        tools: list[dict] | None = None,
        model: str | None = None,
        prompt_revision: str | None = None,
    ) -> LLMTurn:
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
        resolved_model, payload, latency_ms, usage = self._request(
            messages,
            model=model,
            prompt_revision=prompt_revision,
        )
        content = _response_text(payload)
        _log_completion(resolved_model, prompt_revision, latency_ms, usage)
        return LLMResult(
            content=content,
            provider="openai",
            model=resolved_model,
            prompt_revision=prompt_revision,
            latency_ms=latency_ms,
            usage=usage,
        )

    def complete_structured[T: BaseModel](
        self,
        messages: list[ChatMessage],
        schema: type[T],
        *,
        model: str | None = None,
        prompt_revision: str | None = None,
    ) -> T:
        resolved_model, payload, latency_ms, usage = self._request(
            messages,
            model=model,
            prompt_revision=prompt_revision,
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
                model=resolved_model,
                latency_ms=latency_ms,
                prompt_revision=prompt_revision,
            )
        _log_completion(resolved_model, prompt_revision, latency_ms, usage)
        return parsed

    def complete_turn(
        self,
        input_items: list[dict],
        *,
        tools: list[dict] | None = None,
        model: str | None = None,
        prompt_revision: str | None = None,
    ) -> LLMTurn:
        resolved_model, payload, latency_ms, usage = self._request(
            [],
            model=model,
            prompt_revision=prompt_revision,
            input_items=input_items,
            tools=tools,
        )
        tool_calls = _tool_calls(payload)
        if tool_calls:
            _log_completion(resolved_model, prompt_revision, latency_ms, usage)
            return LLMTurn(tool_calls=tool_calls)
        content = _response_text(payload)
        _log_completion(resolved_model, prompt_revision, latency_ms, usage)
        return LLMTurn(content=content)

    def _request(
        self,
        messages: list[ChatMessage],
        *,
        model: str | None,
        prompt_revision: str | None,
        text_format: dict | None = None,
        input_items: list[dict] | None = None,
        tools: list[dict] | None = None,
    ) -> tuple[str, dict, int, TokenUsage | None]:
        if not self._api_key:
            _llm_unavailable(
                "missing_api_key",
                "OpenAI API key is missing.",
                prompt_revision=prompt_revision,
            )

        resolved_model = (model or self._model).strip() or DEFAULT_OPENAI_MODEL
        body: dict = {
            "model": resolved_model,
            "input": input_items
            if input_items is not None
            else [message.model_dump() for message in messages],
            "store": False,
            "max_output_tokens": OPENAI_MAX_OUTPUT_TOKENS,
            "reasoning": {"effort": OPENAI_REASONING_EFFORT},
        }
        if text_format is not None:
            body["text"] = {"format": text_format}
        if tools:
            body["tools"] = tools

        started = time.perf_counter()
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
            _llm_unavailable(
                "timeout",
                "OpenAI did not respond in time.",
                exc,
                model=resolved_model,
                latency_ms=_elapsed_ms(started),
                prompt_revision=prompt_revision,
            )
        except httpx.HTTPStatusError as exc:
            status = exc.response.status_code
            latency_ms = _elapsed_ms(started)
            if status == 401:
                _llm_unavailable(
                    "invalid_api_key",
                    "OpenAI rejected the API key.",
                    exc,
                    model=resolved_model,
                    latency_ms=latency_ms,
                    prompt_revision=prompt_revision,
                )
            if status == 429:
                _llm_unavailable(
                    "rate_limited",
                    "OpenAI rate limit was reached.",
                    exc,
                    model=resolved_model,
                    latency_ms=latency_ms,
                    prompt_revision=prompt_revision,
                )
            _llm_unavailable(
                "provider_error",
                "OpenAI could not complete the request.",
                exc,
                model=resolved_model,
                latency_ms=latency_ms,
                prompt_revision=prompt_revision,
            )
        except httpx.HTTPError as exc:
            _llm_unavailable(
                "connection_error",
                "Could not connect to OpenAI.",
                exc,
                model=resolved_model,
                latency_ms=_elapsed_ms(started),
                prompt_revision=prompt_revision,
            )
        except ValueError as exc:
            _llm_unavailable(
                "invalid_response",
                "OpenAI returned invalid completion data.",
                exc,
                model=resolved_model,
                latency_ms=_elapsed_ms(started),
                prompt_revision=prompt_revision,
            )

        latency_ms = _elapsed_ms(started)
        if not isinstance(payload, dict):
            _llm_unavailable(
                "invalid_response",
                "OpenAI returned invalid completion data.",
                model=resolved_model,
                latency_ms=latency_ms,
                prompt_revision=prompt_revision,
            )
        _raise_for_response_status(
            payload,
            model=resolved_model,
            latency_ms=latency_ms,
            prompt_revision=prompt_revision,
        )
        return resolved_model, payload, latency_ms, _token_usage(payload)


def get_llm_provider() -> LLMProvider:
    """Return the configured provider without contacting a model service."""
    provider_name = get_settings().llm_provider.strip()
    if not provider_name:
        return UnconfiguredLLMProvider()
    if provider_name.casefold() == "openai":
        return OpenAILLMProvider()
    return PendingLLMProvider(provider_name)


def _llm_unavailable(
    code: str,
    message: str,
    exc: BaseException | None = None,
    *,
    model: str | None = None,
    latency_ms: int | None = None,
    prompt_revision: str | None = None,
) -> None:
    _log_failure(code, model, latency_ms, prompt_revision)
    if exc is None:
        raise LLMUnavailable(code, message)
    raise LLMUnavailable(code, message) from exc


def _log_failure(
    code: str,
    model: str | None,
    latency_ms: int | None,
    prompt_revision: str | None = None,
) -> None:
    logger.warning(
        "OpenAI request failed code=%s model=%s prompt_revision=%s latency_ms=%s "
        "max_output_tokens=%s reasoning_effort=%s timeout_s=%s store=false",
        code,
        model or "none",
        prompt_revision or "none",
        latency_ms if latency_ms is not None else "none",
        OPENAI_MAX_OUTPUT_TOKENS,
        OPENAI_REASONING_EFFORT,
        OPENAI_TIMEOUT_SECONDS,
    )


def _log_completion(
    model: str,
    prompt_revision: str | None,
    latency_ms: int,
    usage: TokenUsage | None,
) -> None:
    logger.info(
        "OpenAI completion finished model=%s prompt_revision=%s latency_ms=%s "
        "input_tokens=%s output_tokens=%s reasoning_tokens=%s total_tokens=%s "
        "max_output_tokens=%s reasoning_effort=%s timeout_s=%s store=false",
        model,
        prompt_revision or "none",
        latency_ms,
        _usage_value(usage, "input_tokens"),
        _usage_value(usage, "output_tokens"),
        _usage_value(usage, "reasoning_tokens"),
        _usage_value(usage, "total_tokens"),
        OPENAI_MAX_OUTPUT_TOKENS,
        OPENAI_REASONING_EFFORT,
        OPENAI_TIMEOUT_SECONDS,
    )


def _elapsed_ms(started: float) -> int:
    return max(0, int((time.perf_counter() - started) * 1000))


def _optional_int(value: object) -> int | None:
    return value if type(value) is int else None


def _token_usage(payload: dict) -> TokenUsage | None:
    usage = payload.get("usage")
    if not isinstance(usage, dict):
        return None
    details = usage.get("output_tokens_details")
    reasoning_tokens = None
    if isinstance(details, dict):
        reasoning_tokens = _optional_int(details.get("reasoning_tokens"))
    parsed = TokenUsage(
        input_tokens=_optional_int(usage.get("input_tokens")),
        output_tokens=_optional_int(usage.get("output_tokens")),
        reasoning_tokens=reasoning_tokens,
        total_tokens=_optional_int(usage.get("total_tokens")),
    )
    if parsed.model_dump(exclude_none=True):
        return parsed
    return None


def _usage_value(usage: TokenUsage | None, field: str) -> int | str:
    if usage is None:
        return "none"
    value = getattr(usage, field)
    return value if value is not None else "none"


def _raise_for_response_status(
    payload: dict,
    *,
    model: str,
    latency_ms: int,
    prompt_revision: str | None,
) -> None:
    if _has_refusal(payload):
        _llm_unavailable(
            "refused",
            "OpenAI refused to complete the request.",
            model=model,
            latency_ms=latency_ms,
            prompt_revision=prompt_revision,
        )

    status = payload.get("status")
    if status == "incomplete":
        _llm_unavailable(
            "incomplete",
            "OpenAI returned an incomplete completion.",
            model=model,
            latency_ms=latency_ms,
            prompt_revision=prompt_revision,
        )
    if status == "failed":
        _llm_unavailable(
            "provider_error",
            "OpenAI could not complete the request.",
            model=model,
            latency_ms=latency_ms,
            prompt_revision=prompt_revision,
        )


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


def _tool_calls(payload: dict) -> list[ToolCall]:
    calls: list[ToolCall] = []
    output = payload.get("output")
    if not isinstance(output, list):
        return calls
    for item in output:
        if not isinstance(item, dict) or item.get("type") != "function_call":
            continue
        call_id = item.get("call_id")
        name = item.get("name")
        arguments = item.get("arguments")
        if isinstance(call_id, str) and isinstance(name, str) and isinstance(arguments, str):
            calls.append(ToolCall(call_id=call_id, name=name, arguments=arguments))
    return calls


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
