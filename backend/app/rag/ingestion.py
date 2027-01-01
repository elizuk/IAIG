"""Publish complete filing versions in Qdrant without re-fetching SEC documents."""

import logging
from contextlib import closing, nullcontext
from hashlib import sha256
from itertools import batched
from uuid import NAMESPACE_URL, uuid5

from pydantic import BaseModel
from qdrant_client import QdrantClient, models
from qdrant_client.http.exceptions import ApiException

from app.config import get_settings
from app.rag.embeddings import DIMENSIONS, EmbeddingError, EmbeddingProvider, get_embedding_provider
from app.rag.pipeline import DocumentChunk, DocumentPipeline
from app.tools.sec_edgar import FilingDocument, FilingReference

logger = logging.getLogger(__name__)
# Bump when extraction, chunk semantics or stored payloads change.
PROCESSING_REVISION = 2
DEFAULT_COLLECTION = "documents"


class IndexingError(RuntimeError):
    """The requested document version could not be confirmed."""


class IngestionResult(BaseModel):
    filing: FilingReference
    embedding_provider: str
    embedding_model: str
    document_id: str
    version: str
    chunks: int
    reused: bool


def ensure_collection(client: QdrantClient, collection: str, *, create: bool) -> None:
    if not client.collection_exists(collection):
        if not create:
            raise IndexingError("Missing document collection.")
        client.create_collection(
            collection,
            vectors_config=models.VectorParams(size=DIMENSIONS, distance=models.Distance.COSINE),
        )
    vectors = client.get_collection(collection).config.params.vectors
    if (
        not isinstance(vectors, models.VectorParams)
        or vectors.size != DIMENSIONS
        or vectors.distance != models.Distance.COSINE
        or vectors.multivector_config is not None
        or vectors.datatype == models.Datatype.UINT8
    ):
        raise IndexingError(
            "Incompatible collection. Expected one unnamed 1536-dimensional cosine vector."
        )


def chunk_filter(metadata: dict) -> models.Filter:
    conditions = [
        models.FieldCondition(key=key, match=models.MatchValue(value=value))
        for key, value in metadata.items()
    ]
    return models.Filter(must=[models.HasVectorCondition(has_vector=""), *conditions])


def published_marker(client: QdrantClient, collection: str, document_id: str) -> dict:
    existing = client.retrieve(collection, ids=[document_id], with_vectors=False)
    return (existing[0].payload or {}) if existing else {}


def point_id(version: str, chunk_id: str) -> str:
    return str(uuid5(NAMESPACE_URL, version + chunk_id))


def _point(chunk: DocumentChunk, vector: list[float], metadata: dict) -> models.PointStruct:
    evidence = chunk.evidence
    payload = {
        **metadata,
        "chunk_id": chunk.chunk_id,
        "section": chunk.section,
        "index": chunk.index,
        "start_word": chunk.start_word,
        "text": chunk.text,
        "evidence_id": evidence.evidence_id,
        "locator": evidence.locator,
    }
    return models.PointStruct(
        id=point_id(metadata["version"], chunk.chunk_id),
        vector=vector,
        payload=payload,
    )


def _write(client: QdrantClient, collection: str, points: list[models.PointStruct]) -> None:
    result = client.upsert(collection, points=points, wait=True)
    if result.status != models.UpdateStatus.COMPLETED:
        raise IndexingError("Qdrant did not confirm the write.")


def _identity(
    document: FilingDocument, provider: EmbeddingProvider, pipeline: DocumentPipeline
) -> dict:
    filing = document.filing
    document_id = str(
        uuid5(NAMESPACE_URL, f"sec:{filing.cik}:{filing.form}:{filing.accession_number}")
    )
    settings = (
        filing.model_dump_json(),
        provider.provider,
        provider.model,
        DIMENSIONS,
        PROCESSING_REVISION,
        pipeline.max_words,
        pipeline.overlap,
    )
    digest = sha256(repr(settings).encode())
    digest.update(document.html.encode())
    return {
        "document_id": document_id,
        "version": digest.hexdigest(),
        "embedding_provider": provider.provider,
        "embedding_model": provider.model,
    }


def ingest_document(
    document: FilingDocument,
    *,
    provider: EmbeddingProvider | None = None,
    pipeline: DocumentPipeline | None = None,
    client: QdrantClient | None = None,
    collection: str = DEFAULT_COLLECTION,
) -> IngestionResult:
    """Index the selected filing on demand. The caller owns any injected client."""
    provider = provider or get_embedding_provider()
    pipeline = pipeline or DocumentPipeline()
    identity = _identity(document, provider, pipeline)
    document_id, version = identity["document_id"], identity["version"]
    metadata = {**document.filing.model_dump(mode="json"), **identity}
    scope = chunk_filter(metadata)
    try:
        connection = (
            nullcontext(client)
            if client is not None
            else closing(QdrantClient(url=get_settings().qdrant_url))
        )
        with connection as db:
            ensure_collection(db, collection, create=True)
            marker = published_marker(db, collection, document_id)
            if (
                marker
                and marker.get("active_version") == version
                and marker.get("chunks", 0) > 0
                and marker["chunks"] == db.count(collection, count_filter=scope, exact=True).count
            ):
                return IngestionResult(
                    **identity, filing=document.filing, chunks=marker["chunks"], reused=True
                )

            try:
                chunks = pipeline.process(document)
            except ValueError:
                raise IndexingError("No supported 10-K sections to index.") from None
            vectors = provider.embed_texts([chunk.text for chunk in chunks])
            if not chunks or len(vectors) != len(chunks):
                raise IndexingError("Expected one vector per filing chunk.")
            points = (
                _point(chunk, vector, metadata)
                for chunk, vector in zip(chunks, vectors, strict=True)
            )
            for batch in batched(points, 64):
                _write(db, collection, list(batch))
            if db.count(collection, count_filter=scope, exact=True).count != len(chunks):
                raise IndexingError("Incomplete filing index.")

            # One vectorless point per filing publishes the version only after all writes.
            manifest = models.PointStruct(
                id=document_id,
                vector={},
                payload={"active_version": version, "chunks": len(chunks)},
            )
            _write(db, collection, [manifest])
            logger.info("Document indexed cik=%s chunks=%d", document.filing.cik, len(chunks))
            return IngestionResult(
                **identity, filing=document.filing, chunks=len(chunks), reused=False
            )
    except EmbeddingError, IndexingError:
        raise
    except ApiException, OSError, RuntimeError, ValueError:
        logger.warning("Document indexing failed code=qdrant_error cik=%s", document.filing.cik)
    raise IndexingError("Qdrant index operation failed.")
