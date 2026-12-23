"""Qdrant retrieval.

The client uses the Qdrant URL from configuration, which is
``http://qdrant:6333`` inside Compose. Connecting and searching are left
for a later change; constructing this object does not open a connection.
"""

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
        """Open a client. Callers should use this only when retrieval is implemented."""
        return QdrantClient(url=self.url)

    def search(self, query_vector: list[float], limit: int = 5) -> list[RetrievedChunk]:
        raise NotImplementedError(
            f"Retrieval from {self.url} collection '{self.collection}' is not implemented yet."
        )
