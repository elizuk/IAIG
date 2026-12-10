"""HTTP entry points for company lookup and local health diagnostics."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query

from app.config import APP_NAME, APP_VERSION, get_settings
from app.database.connection import database_status
from app.models.schemas import CompanyListing, DependencyStatus, HealthResponse, StatusResponse
from app.services.company_catalog import CompanyCatalog, get_company_catalog
from app.tools.sec_edgar import SecCatalogUnavailable

router = APIRouter()


@router.get("/api/v1/companies/resolve", response_model=CompanyListing, tags=["companies"])
def resolve_company(
    query: Annotated[str, Query(min_length=1, max_length=200)],
    catalog: Annotated[CompanyCatalog, Depends(get_company_catalog)],
) -> CompanyListing:
    """Return a catalog listing for a ticker or an unambiguous company name."""
    # Query length validation also accepts spaces, so reject blank input here.
    if not query.strip():
        raise HTTPException(status_code=422, detail="Enter a company name or ticker.")

    try:
        matches = catalog.matches(query)
    except SecCatalogUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc

    if not matches:
        raise HTTPException(status_code=404, detail="No exchange listing matched in the SEC catalog.")
    if len(matches) > 1:
        # A company can have multiple listed instruments. Let the caller choose the ticker.
        raise HTTPException(
            status_code=409,
            detail={
                "message": "Multiple exchange listings match. Enter a ticker.",
                "matches": [match.model_dump() for match in matches[:10]],
            },
        )
    return matches[0]


def _configuration_state(value: str) -> str:
    """Report whether a setting is present without exposing its value."""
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
