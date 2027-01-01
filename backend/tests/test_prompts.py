import httpx
import pytest

from app.prompts import load_prompt, render_prompt
from app.services.llm_provider import ChatMessage, OpenAILLMProvider


def _response(status, **kwargs):
    return httpx.Response(
        status,
        request=httpx.Request("POST", "https://api.openai.com/v1/responses"),
        **kwargs,
    )


def test_active_prompts_have_stable_revision_ids():
    system = load_prompt("uc1_system")
    plain = load_prompt("plain_analysis")
    fundamental = load_prompt("fundamental_analysis")

    assert system.revision_id == "uc1_system@v1"
    assert "Do not invent figures" in system.text
    assert plain.revision_id == "plain_analysis@v2"
    assert fundamental.revision_id == "fundamental_analysis@v9"
    assert load_prompt("fundamental_rag").revision_id == "fundamental_rag@v5"


def test_render_prompt_fills_the_subject():
    prompt = render_prompt("plain_analysis", subject="AAPL")

    assert "Analyse AAPL" in prompt.text
    assert prompt.revision_id == "plain_analysis@v2"


def test_unknown_prompt_is_rejected():
    with pytest.raises(KeyError):
        load_prompt("missing_prompt")


def test_completion_records_the_prompt_revision(monkeypatch):
    monkeypatch.setattr(
        httpx,
        "post",
        lambda *args, **kwargs: _response(
            200,
            json={
                "output": [
                    {
                        "type": "message",
                        "content": [{"type": "output_text", "text": "Insufficient evidence."}],
                    }
                ]
            },
        ),
    )
    prompt = load_prompt("uc1_system")
    result = OpenAILLMProvider(api_key="fixture-key").complete(
        [ChatMessage(role="system", content=prompt.text)],
        prompt_revision=prompt.revision_id,
    )

    assert result.prompt_revision == "uc1_system@v1"
