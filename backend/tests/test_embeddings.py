"""Fixed OpenAI responses only."""

import json

import httpx
import pytest

from app.config import get_settings
from app.rag.embeddings import (
    BATCH_SIZE,
    DIMENSIONS,
    EmbeddingError,
    OpenAIEmbeddingProvider,
    get_embedding_provider,
)


def _response(body, status=200):
    return httpx.Response(
        status, content=body, request=httpx.Request("POST", "https://example.test")
    )


def test_configured_batches_restore_input_order(monkeypatch, caplog):
    monkeypatch.setenv("EMBEDDING_PROVIDER", "openai")
    monkeypatch.setenv("EMBEDDING_MODEL", "text-embedding-3-small")
    monkeypatch.setenv("LLM_API_KEY", "fixture-key")
    get_settings.cache_clear()
    try:
        provider = get_embedding_provider()
    finally:
        get_settings.cache_clear()
    sizes = []

    def post(url, *, json, headers, timeout):
        assert url == "https://api.openai.com/v1/embeddings"
        assert headers["Authorization"] == "Bearer fixture-key"
        assert timeout == 30 and json["dimensions"] == 1536 and json["encoding_format"] == "float"
        assert json["model"] == "text-embedding-3-small"
        sizes.append(len(json["input"]))
        rows = [
            {"index": i, "embedding": [float(t.split()[-1])] + [0.123456] * 1535}
            for i, t in enumerate(json["input"])
        ]
        return httpx.Response(200, json={"data": rows[::-1]}, request=httpx.Request("POST", url))

    monkeypatch.setattr(httpx, "post", post)
    with caplog.at_level("INFO"):
        vectors = provider.embed_texts([f"confidential {i}" for i in range(BATCH_SIZE + 2)])
    assert sizes == [BATCH_SIZE, 2]
    assert [v[0] for v in vectors] == list(range(BATCH_SIZE + 2))
    assert "Embedding completed model=text-embedding-3-small" in caplog.text
    assert "latency_ms=" in caplog.text
    assert all(value not in caplog.text for value in ("fixture-key", "confidential", "0.123456"))


def test_empty_input_and_configuration_do_not_send_requests(monkeypatch):
    monkeypatch.setattr(httpx, "post", lambda *a, **kw: pytest.fail("unexpected request"))
    provider = OpenAIEmbeddingProvider("", "model")
    assert provider.embed_texts([]) == []
    with pytest.raises(EmbeddingError, match="missing_api_key"):
        provider.embed_texts(["text"])
    with pytest.raises(EmbeddingError, match="missing_model"):
        OpenAIEmbeddingProvider("key", "").embed_texts(["text"])
    with pytest.raises(EmbeddingError, match="empty_text"):
        OpenAIEmbeddingProvider("key", "model").embed_texts([" "])


@pytest.mark.parametrize(
    "indices,value,size",
    [
        ([0], 1, DIMENSIONS),
        ([0, 0], 1, DIMENSIONS),
        ([0, 2], 1, DIMENSIONS),
        ([-1, 0], 1, DIMENSIONS),
        ([False, 1], 1, DIMENSIONS),
        (["0", 1], 1, DIMENSIONS),
        ([0, None], 1, DIMENSIONS),
        ([0, 1], 1, 1535),
        ([0, 1], float("nan"), DIMENSIONS),
        ([0, 1], float("inf"), DIMENSIONS),
        ([0, 1], "1", DIMENSIONS),
        ([0, 1], True, DIMENSIONS),
    ],
)
def test_bad_vectors_and_indices(monkeypatch, indices, value, size):
    rows = [{"index": i, "embedding": [value] * size} for i in indices]
    if None in indices:
        del rows[-1]["index"]
    monkeypatch.setattr(httpx, "post", lambda *a, **kw: _response(json.dumps({"data": rows})))
    with pytest.raises(EmbeddingError, match="invalid_response") as error:
        OpenAIEmbeddingProvider("key", "model").embed_texts(["a", "b"])
    assert error.value.__context__ is None


@pytest.mark.parametrize(
    "status,code",
    [
        (401, "invalid_api_key"),
        (429, "rate_limited"),
        (503, "provider_error"),
        (200, "invalid_response"),
        (None, "timeout"),
        (0, "connection_error"),
    ],
)
def test_safe_failures(monkeypatch, caplog, status, code):
    def post(*args, **kwargs):
        if status is None:
            raise httpx.ReadTimeout("confidential")
        if status == 0:
            raise httpx.ConnectError("fixture-key")
        return _response("confidential", status)

    monkeypatch.setattr(httpx, "post", post)
    with pytest.raises(EmbeddingError) as error:
        OpenAIEmbeddingProvider("fixture-key", "model").embed_texts(["confidential"])
    assert error.value.code == code and error.value.__context__ is None
    assert f"Embedding failed code={code}" in caplog.text
    for secret in ("confidential", "fixture-key"):
        assert secret not in caplog.text + str(error.value)


@pytest.mark.parametrize(
    "status,error,code",
    [
        (404, {"code": "model_not_found"}, "model_unavailable"),
        (429, {"type": "insufficient_quota"}, "insufficient_quota"),
        (429, {"code": "rate_limit_exceeded"}, "rate_limited"),
    ],
)
def test_embedding_error_classification(monkeypatch, status, error, code):
    response = _response(json.dumps({"error": error}), status)
    monkeypatch.setattr(httpx, "post", lambda *a, **kw: response)
    with pytest.raises(EmbeddingError) as failure:
        OpenAIEmbeddingProvider("fixture", "model").embed_texts(["query"])
    assert failure.value.code == code
