"""Investment Assistant API entrypoint."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.api.routes import router
from app.config import APP_NAME, APP_VERSION, get_settings
from app.database.connection import dispose_engine, init_db


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    """Open SQLite on startup. External APIs are not contacted."""
    init_db()
    yield
    dispose_engine()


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
