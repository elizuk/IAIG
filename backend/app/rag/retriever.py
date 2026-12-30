"""Lazy Qdrant connection for indexing. Search remains unimplemented."""

from pydantic import BaseModel, Field
from qdrant_client import QdrantClient

from app.config import get_settings

DEFAULT_COLLECTION = "documents"


class RetrievedChunk(BaseModel):
    text: str
    score: float
    metadata: dict[str, str] = Field(default_factory=dict)


class QdrantRetriever:
    """Placeholder search client for the shared vector collection."""

    def __init__(self, url: str | None = None, collection: str = DEFAULT_COLLECTION) -> None:
        self.url = url or get_settings().qdrant_url
        self.collection = collection

    def connect(self) -> QdrantClient:
        """Open a client only when requested by the caller."""
        return QdrantClient(url=self.url)

    def search(self, query_vector: list[float], limit: int = 5) -> list[RetrievedChunk]:
        raise NotImplementedError(
            f"Retrieval from {self.url} collection '{self.collection}' is not implemented yet."
        )
