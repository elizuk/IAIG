"""Runtime configuration loaded from environment variables.

API keys are optional. The process starts with empty provider settings so
local development and tests do not need external credentials.
"""

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

APP_NAME = "Investment Assistant"
APP_VERSION = "0.1.0"
DEFAULT_OPENAI_MODEL = "gpt-6-luna"

_BACKEND_ROOT = Path(__file__).resolve().parents[1]
_REPO_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    """Application settings. Environment variables override file values."""

    model_config = SettingsConfigDict(
        env_file=(_REPO_ROOT / ".env", _BACKEND_ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_env: str = "development"
    log_level: str = "INFO"
    api_host: str = "0.0.0.0"
    api_port: int = 8000
    database_path: str = "data/investments.db"
    qdrant_url: str = "http://qdrant:6333"
    llm_provider: str = ""
    llm_api_key: str = ""
    llm_model: str = DEFAULT_OPENAI_MODEL
    embedding_provider: str = ""
    embedding_model: str = "text-embedding-3-small"
    sec_user_agent: str = "InvestmentAssistant contact@example.com"
    market_data_api_key: str = ""


@lru_cache
def get_settings() -> Settings:
    """Return cached settings. Call ``cache_clear()`` in tests after env changes."""
    return Settings()
