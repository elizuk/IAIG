"""Investment Assistant API entrypoint."""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.api.routes import router
from app.config import APP_NAME, APP_VERSION, get_settings
from app.database.connection import dispose_engine, init_db
from app.logging_config import configure_logging, presence

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    """Open SQLite on startup. External APIs are not contacted."""
    settings = get_settings()
    configure_logging(settings.log_level)
    init_db()
    logger.info(
        "Backend started env=%s llm=%s embeddings=%s market_data=%s",
        settings.app_env,
        presence(settings.llm_provider),
        presence(settings.embedding_provider),
        presence(settings.market_data_api_key),
    )
    yield
    dispose_engine()
    logger.info("Backend stopped")


app = FastAPI(
    title=APP_NAME,
    summary="Backend API for the investment assistant MVP.",
    version=APP_VERSION,
    lifespan=lifespan,
)
app.include_router(router)


if __name__ == "__main__":
    import uvicorn

    settings = get_settings()
    uvicorn.run(
        "app.main:app",
        host=settings.api_host,
        port=settings.api_port,
        reload=settings.app_env == "development",
    )
