"""Read ranked, cited passages from one published filing version."""

import logging
from contextlib import closing, nullcontext
from math import isfinite

from pydantic import FiniteFloat, ValidationError
from qdrant_client import QdrantClient, models
from qdrant_client.http.exceptions import ApiException

from app.config import get_settings
from app.rag.embeddings import DIMENSIONS, EmbeddingError, EmbeddingProvider, get_embedding_provider
from app.rag.ingestion import (
    DEFAULT_COLLECTION,
    IndexingError,
    IngestionResult,
    chunk_filter,
    ensure_collection,
    point_id,
    published_marker,
)
from app.rag.pipeline import DocumentChunk

logger = logging.getLogger(__name__)


class RetrievalError(RuntimeError):
    def __init__(self, code: str):
        super().__init__(f"Document retrieval failed: {code}")
        self.code = code


class RetrievedChunk(DocumentChunk, strict=True):
    """Cosine similarity ranks the passage, without assessing factual accuracy."""

    score: FiniteFloat


def _passage(
    point: models.ScoredPoint, document: IngestionResult, metadata: dict
) -> RetrievedChunk:
    payload = point.payload or {}
    try:
        chunk = RetrievedChunk(
            filing=document.filing,
            score=point.score,
            text=payload["text"],
            section=payload["section"],
            index=payload["index"],
            start_word=payload["start_word"],
        )
    except KeyError, ValidationError:
        pass
    else:
        evidence = chunk.evidence
        if (
            all(payload.get(key) == value for key, value in metadata.items())
            and chunk.text.strip()
            and chunk.section.strip()
            and 0 <= chunk.index < document.chunks
            and chunk.start_word >= 0
            and payload.get("chunk_id") == chunk.chunk_id
            and point.id == point_id(document.version, chunk.chunk_id)
            and payload.get("locator") == evidence.locator
            and payload.get("evidence_id") == evidence.evidence_id
        ):
            return chunk
    raise RetrievalError("invalid_payload")


class QdrantRetriever:
    def __init__(
        self,
        url: str | None = None,
        collection: str = DEFAULT_COLLECTION,
        *,
        client: QdrantClient | None = None,
        provider: EmbeddingProvider | None = None,
    ) -> None:
        self.url = url or get_settings().qdrant_url
        self.collection = collection
        self._client = client
        self._provider = provider

    def connect(self) -> QdrantClient:
        return QdrantClient(url=self.url)

    def search(self, query: str, document: IngestionResult, limit: int = 5) -> list[RetrievedChunk]:
        """Search using a trusted ingestion result. Never acquire or publish documents."""
        if not isinstance(query, str) or not query.strip():
            raise ValueError("A nonempty query is required.")
        if type(limit) is not int or not 1 <= limit <= 10:
            raise ValueError("The result limit must be an integer from 1 to 10.")
        if not isinstance(document, IngestionResult) or document.filing.form != "10-K":
            raise ValueError("A trusted 10-K ingestion result is required.")

        try:
            connection = (
                nullcontext(self._client) if self._client is not None else closing(self.connect())
            )
            with connection as db:
                results = self._search(db, query.strip(), document, limit)
        except RetrievalError as exc:
            logger.warning("Document retrieval failed code=%s", exc.code)
            raise
        except EmbeddingError as exc:
            logger.warning("Document retrieval failed code=%s", exc.code)
            raise
        except IndexingError:
            logger.warning("Document retrieval failed code=collection_error")
            raise
        except ApiException, OSError, RuntimeError, ValueError:
            logger.warning("Document retrieval failed code=qdrant_error")
        else:
            logger.info(
                "Document retrieval completed cik=%s results=%d", document.filing.cik, len(results)
            )
            return results
        raise RetrievalError("qdrant_error")

    def _search(
        self, db: QdrantClient, query: str, document: IngestionResult, limit: int
    ) -> list[RetrievedChunk]:
        ensure_collection(db, self.collection, create=False)
        marker = published_marker(db, self.collection, document.document_id)
        if not marker:
            raise RetrievalError("missing_index")
        if marker.get("active_version") != document.version:
            raise RetrievalError("stale_version")
        metadata = {
            **document.filing.model_dump(mode="json"),
            "document_id": document.document_id,
            "version": document.version,
            "embedding_provider": document.embedding_provider,
            "embedding_model": document.embedding_model,
        }
        scope = chunk_filter(metadata)
        if (
            document.chunks < 1
            or marker.get("chunks") != document.chunks
            or db.count(self.collection, count_filter=scope, exact=True).count != document.chunks
        ):
            raise RetrievalError("incomplete_index")

        provider = self._provider or get_embedding_provider()
        if (
            provider.provider != document.embedding_provider
            or provider.model != document.embedding_model
        ):
            raise RetrievalError("embedding_mismatch")
        vectors = provider.embed_texts([query])
        if (
            len(vectors) != 1
            or len(vectors[0]) != DIMENSIONS
            or not all(type(value) in (float, int) and isfinite(value) for value in vectors[0])
        ):
            raise EmbeddingError("invalid_response")
        points = db.query_points(
            self.collection,
            query=vectors[0],
            query_filter=scope,
            limit=limit,
            with_payload=True,
            with_vectors=False,
        ).points
        if published_marker(db, self.collection, document.document_id) != marker:
            raise RetrievalError("stale_version")
        return [_passage(point, document, metadata) for point in points]
