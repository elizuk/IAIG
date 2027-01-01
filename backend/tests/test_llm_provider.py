import json

import httpx
import pytest

from app.models.schemas import FundamentalAnalysis
from app.config import get_settings
from pydantic import BaseModel

from app.services.llm_provider import (
    ChatMessage,
    LLMUnavailable,
    OpenAILLMProvider,
    PendingLLMProvider,
    UnconfiguredLLMProvider,
    get_llm_provider,
)


class _PlainAssessment(BaseModel):
    horizon: str
    summary: str


def _response(status, **kwargs):
    return httpx.Response(
        status,
        request=httpx.Request("POST", "https://api.openai.com/v1/responses"),
        **kwargs,
    )


def test_openai_provider_is_selected_without_calling_the_api(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "openai")
    monkeypatch.setenv("LLM_API_KEY", "")
    get_settings.cache_clear()

    provider = get_llm_provider()

    assert isinstance(provider, OpenAILLMProvider)
    get_settings.cache_clear()


def test_empty_provider_still_needs_no_api_key(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "")
    monkeypatch.setenv("LLM_API_KEY", "")
    get_settings.cache_clear()

    assert isinstance(get_llm_provider(), UnconfiguredLLMProvider)
    get_settings.cache_clear()


def test_openai_completion_reads_output_text(monkeypatch):
    def fake_post(*args, **kwargs):
        assert kwargs["headers"]["Authorization"] == "Bearer fixture-key"
        assert kwargs["json"]["model"] == "gpt-6-luna"
        assert kwargs["json"]["store"] is False
        assert kwargs["json"]["max_output_tokens"] == 4096
        assert kwargs["json"]["reasoning"] == {"effort": "medium"}
        assert "temperature" not in kwargs["json"]
        assert kwargs["timeout"] == 30.0
        return _response(
            200,
            json={
                "model": "gpt-6-luna",
                "usage": {
                    "input_tokens": 12,
                    "output_tokens": 6,
                    "total_tokens": 18,
                    "output_tokens_details": {"reasoning_tokens": 2},
                },
                "output": [
                    {
                        "type": "message",
                        "content": [{"type": "output_text", "text": "Hold for further review."}],
                    }
                ],
            },
        )

    monkeypatch.setattr(httpx, "post", fake_post)
    result = OpenAILLMProvider(api_key="fixture-key", model="").complete(
        [ChatMessage(role="user", content="Summarize the evidence.")],
        prompt_revision="uc1_system@v1",
    )

    assert result.content == "Hold for further review."
    assert result.provider == "openai"
    assert result.model == "gpt-6-luna"
    assert result.latency_ms is not None
    assert result.usage is not None
    assert result.usage.input_tokens == 12
    assert result.usage.output_tokens == 6
    assert result.usage.reasoning_tokens == 2
    assert result.usage.total_tokens == 18


def test_missing_openai_key_does_not_send_a_request(monkeypatch):
    monkeypatch.setattr(
        httpx,
        "post",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("no request")),
    )
    with pytest.raises(LLMUnavailable) as error:
        OpenAILLMProvider(api_key="").complete([ChatMessage(role="user", content="Hi")])
    assert error.value.code == "missing_api_key"


def test_openai_auth_error_omits_the_api_key(monkeypatch, caplog):
    monkeypatch.setattr(
        httpx,
        "post",
        lambda *args, **kwargs: _response(401, text="invalid fixture-key"),
    )
    with caplog.at_level("WARNING", logger="app.services.llm_provider"):
        with pytest.raises(LLMUnavailable) as error:
            OpenAILLMProvider(api_key="fixture-key").complete(
                [ChatMessage(role="user", content="Hi")]
            )
    assert error.value.code == "invalid_api_key"
    assert "OpenAI request failed code=invalid_api_key" in caplog.text
    assert "fixture-key" not in str(error.value)
    assert "fixture-key" not in caplog.text
    assert "Bearer" not in caplog.text


def test_openai_timeout_is_reported(monkeypatch):
    monkeypatch.setattr(
        httpx,
        "post",
        lambda *args, **kwargs: (_ for _ in ()).throw(httpx.TimeoutException("slow")),
    )
    with pytest.raises(LLMUnavailable) as error:
        OpenAILLMProvider(api_key="fixture-key").complete([ChatMessage(role="user", content="Hi")])
    assert error.value.code == "timeout"


def test_structured_completion_validates_the_schema(monkeypatch):
    def fake_post(*args, **kwargs):
        text_format = kwargs["json"]["text"]["format"]
        assert text_format["type"] == "json_schema"
        assert text_format["strict"] is True
        assert text_format["schema"]["additionalProperties"] is False
        return _response(
            200,
            json={
                "status": "completed",
                "output": [
                    {
                        "type": "message",
                        "content": [
                            {
                                "type": "output_text",
                                "text": '{"horizon":"long-term","summary":"Evidence is limited."}',
                            }
                        ],
                    }
                ],
            },
        )

    monkeypatch.setattr(httpx, "post", fake_post)
    result = OpenAILLMProvider(api_key="fixture-key").complete_structured(
        [ChatMessage(role="user", content="Assess AAPL.")],
        _PlainAssessment,
    )

    assert result.horizon == "long-term"
    assert result.summary == "Evidence is limited."


def test_structured_completion_rejects_schema_mismatch(monkeypatch):
    monkeypatch.setattr(
        httpx,
        "post",
        lambda *args, **kwargs: _response(
            200,
            json={
                "status": "completed",
                "output": [
                    {
                        "type": "message",
                        "content": [{"type": "output_text", "text": '{"horizon":"long-term"}'}],
                    }
                ],
            },
        ),
    )
    with pytest.raises(LLMUnavailable) as error:
        OpenAILLMProvider(api_key="fixture-key").complete_structured(
            [ChatMessage(role="user", content="Assess AAPL.")],
            _PlainAssessment,
        )
    assert error.value.code == "invalid_structured_output"


def test_openai_refusal_is_reported(monkeypatch):
    monkeypatch.setattr(
        httpx,
        "post",
        lambda *args, **kwargs: _response(
            200,
            json={
                "status": "completed",
                "output": [
                    {
                        "type": "message",
                        "content": [{"type": "refusal", "refusal": "Cannot assist."}],
                    }
                ],
            },
        ),
    )
    with pytest.raises(LLMUnavailable) as error:
        OpenAILLMProvider(api_key="fixture-key").complete([ChatMessage(role="user", content="Hi")])
    assert error.value.code == "refused"


def test_openai_incomplete_response_is_reported(monkeypatch):
    monkeypatch.setattr(
        httpx,
        "post",
        lambda *args, **kwargs: _response(
            200,
            json={
                "status": "incomplete",
                "incomplete_details": {"reason": "max_output_tokens"},
                "output": [
                    {
                        "type": "message",
                        "content": [{"type": "output_text", "text": "Partial"}],
                    }
                ],
            },
        ),
    )
    with pytest.raises(LLMUnavailable) as error:
        OpenAILLMProvider(api_key="fixture-key").complete([ChatMessage(role="user", content="Hi")])
    assert error.value.code == "incomplete"


def test_completion_trace_omits_secrets_and_message_text(monkeypatch, caplog):
    monkeypatch.setattr(
        httpx,
        "post",
        lambda *args, **kwargs: _response(
            200,
            json={
                "usage": {"input_tokens": 9, "output_tokens": 4, "total_tokens": 13},
                "output": [
                    {
                        "type": "message",
                        "content": [{"type": "output_text", "text": "Secret filing excerpt."}],
                    }
                ],
            },
        ),
    )
    with caplog.at_level("INFO", logger="app.services.llm_provider"):
        OpenAILLMProvider(api_key="fixture-key").complete(
            [ChatMessage(role="user", content="Confidential prompt.")],
            prompt_revision="plain_analysis@v1",
        )

    assert "OpenAI completion finished" in caplog.text
    assert "prompt_revision=plain_analysis@v1" in caplog.text
    assert "input_tokens=9" in caplog.text
    assert "output_tokens=4" in caplog.text
    assert "max_output_tokens=4096" in caplog.text
    assert "reasoning_effort=medium" in caplog.text
    assert "latency_ms=" in caplog.text
    assert "fixture-key" not in caplog.text
    assert "Bearer" not in caplog.text
    assert "Confidential prompt." not in caplog.text
    assert "Secret filing excerpt." not in caplog.text


def test_timeout_trace_records_latency_without_the_api_key(monkeypatch, caplog):
    monkeypatch.setattr(
        httpx,
        "post",
        lambda *args, **kwargs: (_ for _ in ()).throw(httpx.TimeoutException("slow")),
    )
    with caplog.at_level("WARNING", logger="app.services.llm_provider"):
        with pytest.raises(LLMUnavailable) as error:
            OpenAILLMProvider(api_key="fixture-key").complete(
                [ChatMessage(role="user", content="Confidential prompt.")]
            )
    assert error.value.code == "timeout"
    assert "OpenAI request failed code=timeout" in caplog.text
    assert "latency_ms=" in caplog.text
    assert "fixture-key" not in caplog.text
    assert "Confidential prompt." not in caplog.text


def test_openai_rate_limit_is_reported(monkeypatch):
    monkeypatch.setattr(
        httpx,
        "post",
        lambda *args, **kwargs: _response(429, text="slow down"),
    )
    with pytest.raises(LLMUnavailable) as error:
        OpenAILLMProvider(api_key="fixture-key").complete([ChatMessage(role="user", content="Hi")])
    assert error.value.code == "rate_limited"


@pytest.mark.parametrize(
    "status,code,expected",
    [
        (404, "model_not_found", "model_unavailable"),
        (404, "model_retired", "model_unavailable"),
        (404, "private-error", "provider_error"),
        (429, "insufficient_quota", "insufficient_quota"),
        (429, "rate_limit_exceeded", "rate_limited"),
    ],
)
def test_safe_openai_error_codes(monkeypatch, caplog, status, code, expected):
    payload = {"error": {"code": code, "message": "private response"}}
    monkeypatch.setattr(httpx, "post", lambda *a, **kw: _response(status, json=payload))
    with pytest.raises(LLMUnavailable) as failure:
        OpenAILLMProvider(api_key="fixture-key").complete([])
    assert failure.value.code == expected
    assert f"code={expected}" in caplog.text
    assert "private" not in caplog.text + str(failure.value)
    assert failure.value.__context__ is None


def test_structured_failure_preserves_usage_and_only_safe_locations(monkeypatch, caplog):
    output = {
        "selected_metrics": [],
        "summary": "private conclusion",
        "claims": [
            {
                "kind": "fact",
                "statement": "private statement",
                "metric_refs": [],
                "evidence_ids": "private input",
                "private key": "private",
            }
        ],
    }
    payload = {
        "output_text": json.dumps(output),
        "usage": {
            "input_tokens": 11,
            "output_tokens": 7,
            "total_tokens": 18,
            "output_tokens_details": {"reasoning_tokens": 3},
        },
    }
    monkeypatch.setattr(httpx, "post", lambda *a, **kw: _response(200, json=payload))
    with pytest.raises(LLMUnavailable) as failure:
        OpenAILLMProvider(api_key="fixture-key", model="gpt-6-luna").complete_structured(
            [ChatMessage(role="user", content="private prompt")],
            FundamentalAnalysis,
            prompt_revision="test@v4",
        )
    assert failure.value.code == "invalid_structured_output"
    assert failure.value.__context__ is None
    for field in (
        "schema=FundamentalAnalysis",
        "claims.0.evidence_ids=list_type",
        "extra_forbidden",
        "model=gpt-6-luna",
        "prompt_revision=test@v4",
        "latency_ms=",
        "input_tokens=11",
        "output_tokens=7",
        "reasoning_tokens=3",
        "total_tokens=18",
    ):
        assert field in caplog.text
    for secret in ("private", "fixture-key", "Bearer", "Authorization"):
        assert secret not in caplog.text + str(failure.value)


def test_openai_server_error_is_reported(monkeypatch):
    monkeypatch.setattr(
        httpx,
        "post",
        lambda *args, **kwargs: _response(500, text="unavailable"),
    )
    with pytest.raises(LLMUnavailable) as error:
        OpenAILLMProvider(api_key="fixture-key").complete([ChatMessage(role="user", content="Hi")])
    assert error.value.code == "provider_error"


def test_openai_connection_error_is_reported(monkeypatch):
    monkeypatch.setattr(
        httpx,
        "post",
        lambda *args, **kwargs: (_ for _ in ()).throw(httpx.ConnectError("offline")),
    )
    with pytest.raises(LLMUnavailable) as error:
        OpenAILLMProvider(api_key="fixture-key").complete([ChatMessage(role="user", content="Hi")])
    assert error.value.code == "connection_error"


def test_openai_invalid_json_is_reported(monkeypatch):
    monkeypatch.setattr(
        httpx,
        "post",
        lambda *args, **kwargs: _response(200, text="not-json"),
    )
    with pytest.raises(LLMUnavailable) as error:
        OpenAILLMProvider(api_key="fixture-key").complete([ChatMessage(role="user", content="Hi")])
    assert error.value.code == "invalid_response"


def test_openai_empty_completion_is_reported(monkeypatch):
    monkeypatch.setattr(
        httpx,
        "post",
        lambda *args, **kwargs: _response(
            200,
            json={
                "output": [
                    {
                        "type": "message",
                        "content": [{"type": "output_text", "text": "   "}],
                    }
                ]
            },
        ),
    )
    with pytest.raises(LLMUnavailable) as error:
        OpenAILLMProvider(api_key="fixture-key").complete([ChatMessage(role="user", content="Hi")])
    assert error.value.code == "invalid_response"


def test_openai_reads_top_level_output_text(monkeypatch):
    monkeypatch.setattr(
        httpx,
        "post",
        lambda *args, **kwargs: _response(200, json={"output_text": "From the helper field."}),
    )
    result = OpenAILLMProvider(api_key="fixture-key").complete(
        [ChatMessage(role="user", content="Hi")]
    )

    assert result.content == "From the helper field."
    assert result.usage is None


def test_structured_completion_rejects_invalid_json(monkeypatch):
    monkeypatch.setattr(
        httpx,
        "post",
        lambda *args, **kwargs: _response(
            200,
            json={
                "status": "completed",
                "output": [
                    {
                        "type": "message",
                        "content": [{"type": "output_text", "text": '{"horizon":'}],
                    }
                ],
            },
        ),
    )
    with pytest.raises(LLMUnavailable) as error:
        OpenAILLMProvider(api_key="fixture-key").complete_structured(
            [ChatMessage(role="user", content="Assess AAPL.")],
            _PlainAssessment,
        )
    assert error.value.code == "invalid_structured_output"


def test_unknown_named_provider_has_no_adapter(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "ollama")
    get_settings.cache_clear()

    provider = get_llm_provider()

    assert isinstance(provider, PendingLLMProvider)
    with pytest.raises(NotImplementedError):
        provider.complete([ChatMessage(role="user", content="Hi")])
    get_settings.cache_clear()


@pytest.mark.parametrize(
    ("payload", "code"),
    [
        ({"output_text": "private"}, "invalid_structured_output"),
        ({"output_text": '{"summary":"private"}'}, "invalid_structured_output"),
        (
            {
                "output_text": '{"summary":"private","claims":[{"kind":"fact","statement":"Revenue 100","evidence_ids":null}]}'
            },
            "invalid_structured_output",
        ),
        ({"output": [{"type": "function_call", "arguments": "private"}]}, "invalid_response"),
        ({"output": []}, "invalid_response"),
        (
            {
                "output": [
                    {"type": "message", "content": [{"type": "refusal", "refusal": "private"}]}
                ]
            },
            "refused",
        ),
        ({"status": "incomplete", "output_text": "private"}, "incomplete"),
        ({"output": [{"type": "function_call", "status": "incomplete"}]}, "incomplete"),
        (None, "timeout"),
    ],
)
def test_tool_turn_failures_keep_metadata_and_drop_sensitive_causes(
    monkeypatch, caplog, payload, code
):
    def post(*args, **kwargs):
        if payload is None:
            raise httpx.TimeoutException("private")
        return _response(200, json=payload)

    monkeypatch.setattr(httpx, "post", post)
    provider = OpenAILLMProvider(api_key="secret", model="test-model")
    with pytest.raises(LLMUnavailable) as failure:
        provider.complete_turn(
            [{"role": "user", "content": "confidential"}],
            tools=[{}],
            schema=FundamentalAnalysis,
            prompt_revision="test@v1",
        )
    assert failure.value.code == code
    assert failure.value.__cause__ is failure.value.__context__ is None
    assert f"code={code} model=test-model prompt_revision=test@v1 latency_ms=" in caplog.text
    for value in ("private", "secret", "confidential"):
        assert value not in caplog.text + str(failure.value)
