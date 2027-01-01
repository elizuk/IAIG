"""Real in-memory Qdrant and deterministic vectors. No provider traffic."""

import pytest
from qdrant_client import QdrantClient, models
from qdrant_client.http.models import QueryResponse

from app.rag.embeddings import DIMENSIONS, EmbeddingError
from app.rag.ingestion import IndexingError, ingest_document
from app.rag.pipeline import DocumentPipeline
from app.rag.retriever import QdrantRetriever, RetrievalError
from app.tools.sec_edgar import FilingDocument, FilingReference

DOCUMENT = FilingDocument(
    filing=FilingReference(
        cik="0000320193",
        form="10-K",
        accession_number="0000320193-24-000123",
        filed_on="2024-11-01",
        report_date="2024-09-28",
        url="https://www.sec.gov/Archives/edgar/data/320193/000032019324000123/aapl-20240928.htm",
    ),
    html="<h2>Item 1. Business</h2><p>We manufacture components.</p>"
    "<h2>Item 1A. Risk Factors</h2><p>Supply disruptions affect production.</p>"
    "<h2>Item 1B. Comments</h2><h2>Item 7. Management's Discussion and Analysis</h2>"
    "<p>Costs increased.</p><h2>Item 8. Financial Statements</h2>",
)


class Fixed:
    provider = "fixture"
    model = "two-axes"

    def __init__(self):
        self.calls = []

    def embed_texts(self, texts):
        self.calls.append(texts)
        axes = {"We": [0.0, 1.0], "Supply": [4.0, 3.0], "Costs": [3.0, 4.0]}
        return [axes.get(text.split()[0], [1.0, 0.0]) + [0.0] * (DIMENSIONS - 2) for text in texts]


@pytest.fixture
def indexed():
    db = QdrantClient(":memory:")
    provider = Fixed()
    ref = ingest_document(DOCUMENT, client=db, provider=provider)
    yield db, provider, ref
    db.close()


def test_ranked_retrieval_reconstructs_original_evidence(indexed, caplog):
    db, provider, ref = indexed
    retriever = QdrantRetriever(client=db, provider=provider)
    with caplog.at_level("INFO"):
        rows = retriever.search("  What could interrupt production?  ", ref)
    assert provider.calls[-1] == ["What could interrupt production?"]
    assert [r.score for r in rows] == pytest.approx([0.8, 0.6, 0])
    assert [r.section for r in rows] == ["Item 1A", "Item 7", "Item 1"]
    original = DocumentPipeline().process(DOCUMENT)[1]
    assert rows[0].model_dump(exclude={"score"}) == original.model_dump()
    assert rows[0].evidence.evidence_id == original.evidence.evidence_id
    assert retriever.search("supply", ref, limit=1) == rows[:1]
    assert "Document retrieval completed" in caplog.text
    for secret in ("interrupt production", original.text, "[1.0, 0.0"):
        assert secret not in caplog.text


def test_limits_with_many_points(indexed):
    db, p, _ = indexed
    doc = DOCUMENT.model_copy(
        update={"html": DOCUMENT.html.replace("Costs increased.", "Costs rose. " * 20)}
    )
    ref = ingest_document(
        doc, client=db, provider=p, pipeline=DocumentPipeline(max_words=3, overlap=0)
    )
    retriever = QdrantRetriever(client=db, provider=p)
    assert len(retriever.search("cost", ref)) == 5
    assert len(retriever.search("cost", ref, 10)) == 10


@pytest.mark.parametrize(
    "query,limit", [("", 5), ("  ", 1), (None, 2), ("x", 0), ("x", 11), ("x", True), ("x", 2.5)]
)
def test_invalid_inputs_before_io(indexed, monkeypatch, query, limit):
    _, p, ref = indexed
    retriever = QdrantRetriever(provider=p)
    monkeypatch.setattr(retriever, "connect", lambda: pytest.fail("unexpected connection"))
    with pytest.raises(ValueError):
        retriever.search(query, ref, limit)
    assert len(p.calls) == 1


def test_other_issuers_filings_versions_and_unpublished_replacement(indexed, monkeypatch):
    db, p, ref = indexed
    # More similar passages must not consume the top slot.
    better = DOCUMENT.html.replace("Supply disruptions", "Critical disruptions")
    for changes in (
        {"cik": "0000000001"},
        {"accession_number": "0000320193-25-000001", "filed_on": "2025-11-01"},
    ):
        filing = FilingReference.model_validate({**DOCUMENT.filing.model_dump(), **changes})
        ingest_document(FilingDocument(filing=filing, html=better), client=db, provider=p)
    retriever = QdrantRetriever(client=db, provider=p)
    updated = DOCUMENT.model_copy(update={"html": better})
    upsert = db.upsert

    def interrupt(collection, points, wait):
        if points[0].id == ref.document_id:
            pytest.fail("partial write must not publish")
        return upsert(collection, points=points[:2], wait=wait)

    with monkeypatch.context() as patch:
        patch.setattr(db, "upsert", interrupt)
        with pytest.raises(IndexingError):
            ingest_document(updated, client=db, provider=p)
    assert retriever.search("production", ref, 1)[0].text == "Supply disruptions affect production."
    active = ingest_document(updated, client=db, provider=p)
    assert [c.text for c in retriever.search("production", active)] == [
        "Critical disruptions affect production.",
        "Costs increased.",
        "We manufacture components.",
    ]
    with pytest.raises(RetrievalError, match="stale_version"):
        retriever.search("production", ref)


@pytest.mark.parametrize("problem", ["missing", "partial", "model", "provider", "filing", "count"])
def test_unusable_indexes_fail_before_query_embedding(indexed, problem):
    db, p, ref = indexed
    if problem == "missing":
        db.delete("documents", points_selector=[ref.document_id])
    elif problem == "partial":
        rows, _ = db.scroll("documents")
        db.delete(
            "documents", points_selector=[next(r.id for r in rows if r.id != ref.document_id)]
        )
    elif problem == "count":
        ref = ref.model_copy(update={"chunks": 99})
    elif problem == "filing":
        ref = ref.model_copy(update={"filing": ref.filing.model_copy(update={"cik": "0000000001"})})
    else:
        setattr(p, problem, "other")
    with pytest.raises(RetrievalError):
        QdrantRetriever(client=db, provider=p).search("query", ref)
    assert len(p.calls) == 1


def test_missing_collection_is_not_created_and_incompatible_is_rejected(indexed):
    db, p, ref = indexed
    retriever = QdrantRetriever(collection="other", client=db, provider=p)
    with pytest.raises(IndexingError, match="Missing"):
        retriever.search("query", ref)
    assert not db.collection_exists("other")
    db.create_collection(
        "other", vectors_config=models.VectorParams(size=3, distance=models.Distance.DOT)
    )
    with pytest.raises(IndexingError, match="Incompatible"):
        retriever.search("query", ref)
    assert len(p.calls) == 1


@pytest.mark.parametrize(
    "key,value",
    [
        ("text", None),
        ("text", "incorrect"),
        ("locator", "incorrect"),
        ("evidence_id", "ev_missing"),
        ("chunk_id", "other"),
        ("index", -1),
        ("start_word", "0"),
        ("section", "Item 8"),
    ],
)
def test_bad_payload_is_never_cited(indexed, key, value):
    db, p, ref = indexed
    rows, _ = db.scroll("documents")
    point = next(r for r in rows if r.payload.get("section") == "Item 1A")
    db.set_payload("documents", {key: value}, points=[point.id])
    with pytest.raises(RetrievalError, match="invalid_payload") as failure:
        QdrantRetriever(client=db, provider=p).search("query", ref)
    assert failure.value.__context__ is None


def test_empty_results_and_qdrant_failure_are_distinct(indexed, monkeypatch, caplog):
    db, p, ref = indexed
    retriever = QdrantRetriever(client=db, provider=p)
    monkeypatch.setattr(db, "query_points", lambda *a, **kw: QueryResponse(points=[]))
    assert retriever.search("query", ref) == []

    def fail(*a, **kw):
        raise ConnectionError("secret-vector")

    monkeypatch.setattr(db, "query_points", fail)
    with pytest.raises(RetrievalError, match="qdrant_error") as failure:
        retriever.search("secret-query", ref)
    assert failure.value.__context__ is None
    assert "secret" not in caplog.text + str(failure.value)


@pytest.mark.parametrize("bad_response", [[], [[1.0]], [[float("nan")] * DIMENSIONS], None])
def test_embedding_failure_prevents_search(indexed, monkeypatch, bad_response):
    db, p, ref = indexed

    def embed(texts):
        if bad_response is None:
            raise EmbeddingError("timeout")
        return bad_response

    monkeypatch.setattr(p, "embed_texts", embed)
    monkeypatch.setattr(db, "query_points", lambda *a, **kw: pytest.fail("unexpected search"))
    with pytest.raises(EmbeddingError):
        QdrantRetriever(client=db, provider=p).search("query", ref)


def test_version_switch_during_request_is_rejected(indexed, monkeypatch):
    db, p, ref = indexed
    search = db.query_points

    def switch(*args, **kwargs):
        response = search(*args, **kwargs)
        db.set_payload("documents", {"active_version": "new"}, points=[ref.document_id])
        return response

    monkeypatch.setattr(db, "query_points", switch)
    with pytest.raises(RetrievalError, match="stale_version"):
        QdrantRetriever(client=db, provider=p).search("query", ref)
