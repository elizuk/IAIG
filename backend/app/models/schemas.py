"""API response schemas."""

from pydantic import BaseModel, Field


class HealthResponse(BaseModel):
    status: str = Field(examples=["ok"])


class DependencyStatus(BaseModel):
    database: str
    qdrant: str
    llm: str
    embeddings: str
    market_data: str


class StatusResponse(BaseModel):
    name: str
    version: str
    environment: str
    dependencies: DependencyStatus
