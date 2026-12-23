"""Document processing pipeline.

Splits source text into chunks for later embedding. Ingestion is not
implemented yet, and this module does not talk to Qdrant.
"""

from pydantic import BaseModel


class SourceDocument(BaseModel):
    source: str
    text: str


class DocumentChunk(BaseModel):
    source: str
    text: str
    index: int


class DocumentPipeline:
    """Placeholder for parsing and chunking source documents."""

    def process(self, documents: list[SourceDocument]) -> list[DocumentChunk]:
        raise NotImplementedError("Document processing is not implemented yet.")
