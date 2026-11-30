"""HTTP routes. Dependency checks stay local so missing API keys do not fail startup."""

from fastapi import APIRouter

from app.config import APP_NAME, APP_VERSION, get_settings
from app.database.connection import database_status
from app.models.schemas import DependencyStatus, HealthResponse, StatusResponse

router = APIRouter()


def _configuration_state(value: str) -> str:
    return "configured" if value.strip() else "unconfigured"


@router.get("/health", response_model=HealthResponse, tags=["health"])
def health() -> HealthResponse:
    """Liveness check. Does not call external services."""
    return HealthResponse(status="ok")


@router.get("/api/v1/status", response_model=StatusResponse, tags=["status"])
def status() -> StatusResponse:
    """Application metadata and local dependency state.

    Qdrant, the LLM, embeddings, and market data are reported from
    configuration only. This endpoint does not open those connections.
    """
    settings = get_settings()
    return StatusResponse(
        name=APP_NAME,
        version=APP_VERSION,
        environment=settings.app_env,
        dependencies=DependencyStatus(
            database=database_status(),
            qdrant=_configuration_state(settings.qdrant_url),
            llm=_configuration_state(settings.llm_provider),
            embeddings=_configuration_state(settings.embedding_provider),
            market_data=_configuration_state(settings.market_data_api_key),
        ),
    )
