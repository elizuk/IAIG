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


class AnalysisRequest(BaseModel):
    """Subject passed into an agent. ``subject`` is typically a ticker."""

    subject: str = Field(min_length=1)


class AgentFinding(BaseModel):
    """Structured result produced by one agent. Analysis is not implemented yet."""

    agent: str
    subject: str
    summary: str
    status: str = "placeholder"


class FundamentalFinding(AgentFinding):
    agent: str = "fundamental"


class MarketFinding(AgentFinding):
    agent: str = "market"


class RiskFinding(AgentFinding):
    agent: str = "risk"


class ReviewFinding(AgentFinding):
    agent: str = "reviewer"
    sources: list[str] = Field(default_factory=list)


class DecisionFinding(AgentFinding):
    agent: str = "decision"
    outcome: str = "undecided"
