import httpx
import pytest

from app.config import get_settings
from pydantic import BaseModel

from app.services.llm_provider import (
    ChatMessage,
    LLMUnavailable,
    OpenAILLMProvider,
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
        assert kwargs["json"]["model"] == "gpt-6.2-sol"
        assert kwargs["json"]["store"] is False
        assert kwargs["json"]["max_output_tokens"] == 4096
        assert kwargs["json"]["reasoning"] == {"effort": "medium"}
        assert "temperature" not in kwargs["json"]
        assert kwargs["timeout"] == 30.0
        return _response(
            200,
            json={
                "model": "gpt-6.2-sol",
                "output": [
                    {
                        "type": "message",
                        "content": [{"type": "output_text", "text": "Hold for further review."}],
                    }
                ],
            },
        )

    monkeypatch.setattr(httpx, "post", fake_post)
    result = OpenAILLMProvider(api_key="fixture-key").complete(
        [ChatMessage(role="user", content="Summarize the evidence.")]
    )

    assert result.content == "Hold for further review."
    assert result.provider == "openai"
    assert result.model == "gpt-6.2-sol"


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
