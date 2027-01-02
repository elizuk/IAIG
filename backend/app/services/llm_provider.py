"""Vendor-neutral language-model interface and OpenAI adapter.

Startup does not require an API key. Completions use the OpenAI Responses API
when ``LLM_PROVIDER=openai``.
"""

import logging
import re
import time
from typing import Protocol

import httpx
from pydantic import BaseModel, Field, ValidationError

from app.config import DEFAULT_OPENAI_MODEL, get_settings
from app.observations import current_run
from app.tools.http import openai_error_code

logger = logging.getLogger(__name__)

OPENAI_RESPONSES_URL = "https://api.openai.com/v1/responses"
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
    cached_input_tokens: int | None = None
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

    call_id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    arguments: str


class LLMTurn(BaseModel):
    """A tool request with replay items, a parsed result, or plain text."""

    content: str | None = None
    parsed: BaseModel | None = None
    tool_calls: list[ToolCall] = []
    output_items: list[dict] = []
    model: str | None = None
    latency_ms: int | None = None
    usage: TokenUsage | None = None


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
        required_tool: str | None = None,
        schema: type[BaseModel] | None = None,
        model: str | None = None,
        prompt_revision: str | None = None,
    ) -> LLMTurn:
        """Validate a final response against schema when supplied."""


class LLMNotConfigured(RuntimeError):
    """No provider selected."""


class LLMNotSupported(NotImplementedError):
    """The selected provider has no adapter."""


class UnconfiguredLLMProvider:
    """Stand-in used when ``LLM_PROVIDER`` is empty."""

    def complete(
        self,
        messages: list[ChatMessage],
        *,
        model: str | None = None,
        prompt_revision: str | None = None,
    ) -> LLMResult:
        raise LLMNotConfigured(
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
        raise LLMNotConfigured(
            "No LLM provider is configured. Set LLM_PROVIDER before requesting a completion."
        )

    def complete_turn(
        self,
        input_items: list[dict],
        *,
        tools: list[dict] | None = None,
        required_tool: str | None = None,
        schema: type[BaseModel] | None = None,
        model: str | None = None,
        prompt_revision: str | None = None,
    ) -> LLMTurn:
        raise LLMNotConfigured(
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
        raise LLMNotSupported(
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
        raise LLMNotSupported(
            f"LLM provider '{self.provider_name}' has no adapter yet. "
            "Add one for an external API or a local runtime such as Ollama."
        )

    def complete_turn(
        self,
        input_items: list[dict],
        *,
        tools: list[dict] | None = None,
        required_tool: str | None = None,
        schema: type[BaseModel] | None = None,
        model: str | None = None,
        prompt_revision: str | None = None,
    ) -> LLMTurn:
        raise LLMNotSupported(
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
        turn = self.complete_turn(
            [message.model_dump() for message in messages],
            model=model,
            prompt_revision=prompt_revision,
        )
        return LLMResult(
            content=turn.content,
            provider="openai",
            model=turn.model,
            prompt_revision=prompt_revision,
            latency_ms=turn.latency_ms,
            usage=turn.usage,
        )

    def complete_structured[T: BaseModel](
        self,
        messages: list[ChatMessage],
        schema: type[T],
        *,
        model: str | None = None,
        prompt_revision: str | None = None,
    ) -> T:
        turn = self.complete_turn(
            [message.model_dump() for message in messages],
            schema=schema,
            model=model,
            prompt_revision=prompt_revision,
        )
        assert isinstance(turn.parsed, schema)
        return turn.parsed

    def complete_turn(
        self,
        input_items: list[dict],
        *,
        tools: list[dict] | None = None,
        required_tool: str | None = None,
        schema: type[BaseModel] | None = None,
        model: str | None = None,
        prompt_revision: str | None = None,
    ) -> LLMTurn:
        resolved_model = (model or self._model).strip() or DEFAULT_OPENAI_MODEL
        body: dict = {
            "model": resolved_model,
            "input": input_items,
            "store": False,
            "max_output_tokens": OPENAI_MAX_OUTPUT_TOKENS,
            "reasoning": {"effort": OPENAI_REASONING_EFFORT},
        }
        if schema:
            body["text"] = {"format": _json_schema_format(schema)}
        if tools:
            body["tools"] = tools
            if required_tool:
                body["tool_choice"] = {"type": "function", "name": required_tool}
                body["parallel_tool_calls"] = False
            body["include"] = ["reasoning.encrypted_content"]

        usage = None
        started = time.perf_counter()
        try:
            if not self._api_key:
                raise LLMUnavailable("missing_api_key", "OpenAI API key is missing.")
            response = httpx.post(
                OPENAI_RESPONSES_URL,
                headers={"Authorization": f"Bearer {self._api_key}"},
                json=body,
                timeout=OPENAI_TIMEOUT_SECONDS,
            )
            response.raise_for_status()
            payload = response.json()
            if isinstance(payload, dict):
                usage = _token_usage(payload)
            turn = _parse_turn(payload, schema, bool(tools))
        except LLMUnavailable as exc:
            error = exc
        except httpx.TimeoutException:
            error = LLMUnavailable("timeout", "OpenAI did not respond in time.")
        except httpx.HTTPStatusError as exc:
            code = openai_error_code(exc.response)
            messages = {
                "invalid_api_key": "OpenAI rejected the API key.",
                "model_unavailable": "The configured OpenAI model is unavailable. Check LLM_MODEL and access.",
                "insufficient_quota": "OpenAI API quota is exhausted. Check the project budget.",
                "rate_limited": "OpenAI rate limit was reached.",
            }
            error = LLMUnavailable(
                code, messages.get(code, "OpenAI could not complete the request.")
            )
        except httpx.HTTPError:
            error = LLMUnavailable("connection_error", "Could not connect to OpenAI.")
        except ValueError:
            error = LLMUnavailable("invalid_response", "OpenAI returned invalid completion data.")
        else:
            turn.model = resolved_model
            turn.latency_ms = _elapsed_ms(started)
            turn.usage = usage
            _log_completion(resolved_model, prompt_revision, turn.latency_ms, turn.usage)
            return turn

        # Raise outside the handler so transport and validation data stay out of the chain.
        _log_completion(resolved_model, prompt_revision, _elapsed_ms(started), usage, error.code)
        raise error


def get_llm_provider() -> LLMProvider:
    """Return the configured provider without contacting a model service."""
    provider_name = get_settings().llm_provider.strip()
    if not provider_name:
        return UnconfiguredLLMProvider()
    if provider_name.casefold() == "openai":
        return OpenAILLMProvider()
    return PendingLLMProvider(provider_name)


def _log_completion(
    model: str,
    prompt_revision: str | None,
    latency_ms: int,
    usage: TokenUsage | None,
    code: str | None = None,
) -> None:
    if (trace := current_run.get()) and code != "missing_api_key":
        trace.completions.append(
            {
                "model": model,
                "prompt_revision": prompt_revision,
                "latency_ms": latency_ms,
                "error": code,
                "usage": usage.model_dump() if usage else {},
            }
        )
    logger.log(
        logging.WARNING if code else logging.INFO,
        "OpenAI %s model=%s prompt_revision=%s latency_ms=%s "
        "input_tokens=%s output_tokens=%s reasoning_tokens=%s total_tokens=%s "
        "max_output_tokens=%s reasoning_effort=%s timeout_s=%s store=false",
        f"request failed code={code}" if code else "completion finished",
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
    inputs = usage.get("input_tokens_details")
    parsed = TokenUsage(
        input_tokens=_optional_int(usage.get("input_tokens")),
        cached_input_tokens=_optional_int(inputs.get("cached_tokens"))
        if isinstance(inputs, dict)
        else None,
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


def _parse_turn(payload: dict, schema: type[BaseModel] | None, allow_tools: bool) -> LLMTurn:
    if not isinstance(payload, dict):
        raise ValueError
    output = payload.get("output", [])
    if not isinstance(output, list) or not all(isinstance(item, dict) for item in output):
        raise ValueError
    if payload.get("status") == "failed":
        raise LLMUnavailable("provider_error", "OpenAI could not complete the request.")
    if any(item.get("status", "completed") != "completed" for item in [payload, *output]):
        raise LLMUnavailable("incomplete", "OpenAI returned an incomplete completion.")

    parts = []
    for item in output:
        if item.get("type") != "message":
            continue
        content = item.get("content")
        if not isinstance(content, list):
            raise ValueError
        for part in content:
            if not isinstance(part, dict):
                raise ValueError
            if part.get("type") == "refusal":
                raise LLMUnavailable("refused", "OpenAI refused to complete the request.")
            if part.get("type") != "output_text" or not isinstance(part.get("text"), str):
                raise ValueError
            parts.append(part["text"])

    calls = [
        ToolCall.model_validate(item) for item in output if item.get("type") == "function_call"
    ]
    if calls:
        if not allow_tools or len({call.call_id for call in calls}) != len(calls):
            raise ValueError
        return LLMTurn(tool_calls=calls, output_items=output)

    content = "".join(parts).strip() or payload.get("output_text")
    if not isinstance(content, str) or not content.strip():
        raise LLMUnavailable("invalid_response", "OpenAI returned an empty completion.")
    if schema is None:
        return LLMTurn(content=content)
    try:
        return LLMTurn(parsed=schema.model_validate_json(content, extra="forbid"))
    except ValidationError as exc:
        # Extra field names and mapping keys can themselves contain model output.
        spec = schema.model_json_schema()
        fields = {
            name
            for node in [spec, *spec.get("$defs", {}).values()]
            for name in node.get("properties", {})
        }
        details = []
        for issue in exc.errors(include_input=False, include_context=False, include_url=False)[:5]:
            path = ".".join(
                str(key) if isinstance(key, int) or key in fields else "?" for key in issue["loc"]
            )
            details.append(f"{path or 'root'}={issue['type']}")
        logger.warning(
            "OpenAI validation failed schema=%s errors=%s", schema.__name__, ",".join(details)
        )
    raise LLMUnavailable(
        "invalid_structured_output",
        "OpenAI returned a completion that does not match the required schema.",
    )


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
