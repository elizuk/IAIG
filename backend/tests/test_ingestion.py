"""Exercise publication and retries with local Qdrant and fixed vectors."""

from uuid import UUID

import httpx
import pytest
from qdrant_client import QdrantClient, models

from app.rag import ingestion
from app.rag.embeddings import DIMENSIONS, EmbeddingError, OpenAIEmbeddingProvider
from app.rag.ingestion import IndexingError, ingest_document
from app.rag.pipeline import DocumentPipeline
from app.tools.sec_edgar import FilingDocument, FilingReference

DOC = FilingDocument(
    filing=FilingReference(
        cik="0000320193",
        form="10-K",
        accession_number="0000320193-24-000123",
        filed_on="2024-11-01",
        report_date="2024-09-28",
        url="https://www.sec.gov/Archives/edgar/data/320193/000032019324000123/aapl-20240928.htm",
    ),
    html="<h2>Item 1. Business</h2><p>Products.</p><h2>Item 1A. Risk Factors</h2>"
    "<p>Supply risk.</p><h2>Item 1B. Comments</h2>",
)


class Fixed:
    provider = "fixed"
    model = "fixture"
    calls = 0

    def embed_texts(self, texts):
        self.calls += 1
        return [[1.0] + [0.0] * (DIMENSIONS - 1) for _ in texts]


@pytest.fixture
def db():
    client = QdrantClient(":memory:")
    yield client
    client.close()


def test_mocked_openai_vectors_reach_matching_chunks_once(db, monkeypatch):
    requests = []

    def post(url, *, json, **kwargs):
        requests.append(json["input"])
        rows = [
            {"index": i, "embedding": [0.0] * i + [1.0] + [0.0] * (DIMENSIONS - i - 1)}
            for i in (1, 0)
        ]
        return httpx.Response(200, json={"data": rows}, request=httpx.Request("POST", url))

    monkeypatch.setattr(httpx, "post", post)
    provider = OpenAIEmbeddingProvider("fixture", "text-embedding-3-small")
    assert not ingest_document(DOC, client=db, provider=provider).reused
    assert ingest_document(DOC, client=db, provider=provider).reused
    assert requests == [["Products.", "Supply risk."]]
    rows, _ = db.scroll("documents", with_vectors=True)
    for row in rows:
        if "text" in row.payload:
            assert row.payload["embedding_model"] == provider.model
            assert row.vector[requests[0].index(row.payload["text"])] == 1


def test_index_reuse_and_payload(db, monkeypatch):
    provider = Fixed()
    assert not db.collection_exists("documents")
    result = ingest_document(DOC, provider=provider, client=db)
    assert not result.reused and result.chunks == 2
    params = db.get_collection("documents").config.params.vectors
    assert params.size == 1536 and params.distance == models.Distance.COSINE
    rows, _ = db.scroll("documents", with_vectors=True)
    assert len(rows) == 3
    chunk = DocumentPipeline().process(DOC)[0]
    row = next(row for row in rows if row.payload.get("section") == "Item 1")
    assert UUID(row.id).version == 5 and len(row.vector) == 1536
    assert row.payload == {
        **DOC.filing.model_dump(mode="json"),
        "document_id": result.document_id,
        "version": result.version,
        "embedding_provider": "fixed",
        "embedding_model": "fixture",
        "chunk_id": chunk.chunk_id,
        "index": 0,
        "section": "Item 1",
        "start_word": 0,
        "evidence_id": chunk.evidence.evidence_id,
        "locator": chunk.evidence.locator,
        "text": "Products.",
    }
    with monkeypatch.context() as patch:
        patch.setattr(DocumentPipeline, "process", lambda *a: pytest.fail("reparsed"))
        assert ingest_document(DOC, provider=provider, client=db).reused
    assert provider.calls == 1 and db.count("documents").count == 3
    db.delete("documents", points_selector=[row.id])
    assert not ingest_document(DOC, provider=provider, client=db).reused
    assert provider.calls == 2 and db.retrieve("documents", [row.id])[0].payload == row.payload


@pytest.mark.parametrize(
    "size,distance", [(3, models.Distance.COSINE), (1536, models.Distance.DOT)]
)
def test_incompatible_collection_is_untouched(db, size, distance):
    params = models.VectorParams(size=size, distance=distance)
    db.create_collection("documents", vectors_config=params)
    provider = Fixed()
    with pytest.raises(IndexingError, match="Incompatible"):
        ingest_document(DOC, client=db, provider=provider)
    assert provider.calls == 0
    assert db.get_collection("documents").config.params.vectors == params


@pytest.mark.parametrize("change", ["content", "model", "provider", "overlap", "limit", "revision"])
def test_version_switch(db, monkeypatch, change):
    provider = Fixed()
    original = ingest_document(DOC, client=db, provider=provider)
    document = DOC
    pipeline = DocumentPipeline()
    if change == "content":
        document = DOC.model_copy(update={"html": DOC.html.replace("Products.", "Services.")})
    elif change in ("model", "provider"):
        setattr(provider, change, "other")
    elif change == "revision":
        monkeypatch.setattr(ingestion, "PROCESSING_REVISION", ingestion.PROCESSING_REVISION + 1)
    else:
        pipeline = (
            DocumentPipeline(overlap=10) if change == "overlap" else DocumentPipeline(max_words=400)
        )
    new = ingest_document(document, client=db, provider=provider, pipeline=pipeline)
    assert new.document_id == original.document_id and new.version != original.version
    assert provider.calls == 2
    marker = db.retrieve("documents", [original.document_id])[0].payload
    assert marker == {"active_version": new.version, "chunks": 2}
    rows, _ = db.scroll("documents")
    assert sum(row.payload.get("version") == new.version for row in rows) == 2
    assert len(rows) == 5


def test_separate_companies_and_filings(db):
    ids = set()
    for changes in ({}, {"cik": "0000000001"}, {"accession_number": "0000320193-25-000001"}):
        document = FilingDocument(filing=DOC.filing.model_copy(update=changes), html=DOC.html)
        result = ingest_document(document, client=db, provider=Fixed())
        ids.add(result.document_id)
    assert len(ids) == 3 and db.count("documents").count == 9


@pytest.mark.parametrize("failure", ["partial", "publish", "embedding"])
def test_interrupted_replacement_preserves_previous_index(db, monkeypatch, failure, caplog):
    provider = Fixed()
    old = ingest_document(DOC, client=db, provider=provider)
    replacement = DOC.model_copy(update={"html": DOC.html + " "})
    upsert = db.upsert

    def interrupt(collection, points, wait):
        if failure == "partial":
            return upsert(collection, points=points[:1], wait=wait)
        if points[0].id == old.document_id:
            raise RuntimeError("sensitive response")
        return upsert(collection, points=points, wait=wait)

    with monkeypatch.context() as patch:
        if failure == "embedding":

            def fail(texts):
                raise EmbeddingError("timeout")

            patch.setattr(provider, "embed_texts", fail)
        else:
            patch.setattr(db, "upsert", interrupt)
        with pytest.raises((IndexingError, EmbeddingError)) as error:
            ingest_document(replacement, client=db, provider=provider)
        assert "sensitive" not in str(error.value) + caplog.text
        assert error.value.__context__ is None
    assert ingest_document(DOC, client=db, provider=provider).reused
    result = ingest_document(replacement, client=db, provider=provider)
    assert not result.reused and db.count("documents").count == 5
    assert ingest_document(replacement, client=db, provider=provider).reused


def test_qdrant_failure_before_embedding(db, monkeypatch):
    def offline(*args):
        raise ConnectionError("sensitive")

    monkeypatch.setattr(db, "collection_exists", offline)
    provider = Fixed()
    with pytest.raises(IndexingError, match="Qdrant") as error:
        ingest_document(DOC, client=db, provider=provider)
    assert error.value.__context__ is None and provider.calls == 0
