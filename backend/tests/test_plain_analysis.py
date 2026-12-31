"""Plain LLM baseline uses only the subject. Completions are mocked."""

import json

from app import cli
from app.services.llm_provider import LLMResult
from app.services.plain_analysis import run_plain_analysis


class _FakeProvider:
    def __init__(self) -> None:
        self.messages = []
        self.prompt_revision = None

    def complete(self, messages, *, model=None, prompt_revision=None):
        self.messages = messages
        self.prompt_revision = prompt_revision
        return LLMResult(
            content="Horizon is undetermined without evidence.",
            provider="openai",
            model="gpt-6.2-sol",
            prompt_revision=prompt_revision,
        )


def test_plain_analysis_sends_only_the_subject():
    provider = _FakeProvider()
    result = run_plain_analysis("AAPL", provider)

    assert result.mode == "plain"
    assert result.subject == "AAPL"
    assert result.prompt_revision == "plain_system@v1+plain_analysis@v2"
    assert provider.prompt_revision == result.prompt_revision
    assert [m.role for m in provider.messages] == ["system", "user"]
    assert "internal knowledge" in provider.messages[0].content
    assert "snapshot" not in str(provider.messages)
    assert "Analyse AAPL" in provider.messages[1].content
    assert "AnalysisContext" not in provider.messages[1].content
    assert "Horizon is undetermined" in result.content


def test_cli_plain_does_not_gather_a_snapshot(monkeypatch, capsys):
    monkeypatch.setattr(
        cli,
        "get_company_snapshot_service",
        lambda: (_ for _ in ()).throw(AssertionError("plain mode must not gather")),
    )
    monkeypatch.setattr(
        cli,
        "run_plain_analysis",
        lambda query: type(
            "Result",
            (),
            {
                "model_dump_json": lambda self, indent=2: json.dumps(
                    {"mode": "plain", "subject": query, "content": "Insufficient evidence."}
                )
            },
        )(),
    )

    assert cli.main(["AAPL", "--plain"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["mode"] == "plain"
    assert payload["subject"] == "AAPL"
