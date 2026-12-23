"""SQLite engine and session setup.

The database file path comes from configuration. Docker sets it to
``/data/investments.db`` on the backend volume. Session handling stays the
same if a PostgreSQL URL is supplied later; only the URL builder changes.
"""

from collections.abc import Generator
from pathlib import Path

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.config import get_settings


class Base(DeclarativeBase):
    """Declarative base for backend ORM models."""


_engine: Engine | None = None
_SessionLocal: sessionmaker[Session] | None = None


def build_database_url(database_path: str) -> tuple[str, dict[str, object]]:
    """Build a SQLAlchemy URL and driver connect arguments.

    A ``postgresql://`` or ``postgresql+psycopg://`` value is passed through
    so SQLite can be replaced later without rewriting session management.
    """
    if database_path.startswith("postgresql"):
        return database_path, {}

    if database_path == ":memory:":
        return "sqlite:///:memory:", {"check_same_thread": False}

    path = Path(database_path).expanduser()
    if not path.is_absolute():
        path = Path.cwd() / path
    path = path.resolve()
    path.parent.mkdir(parents=True, exist_ok=True)
    return f"sqlite:///{path.as_posix()}", {"check_same_thread": False}


def init_db(database_path: str | None = None) -> None:
    """Create the engine, session factory, and any missing tables."""
    global _engine, _SessionLocal

    if _engine is not None:
        _engine.dispose()

    path = database_path if database_path is not None else get_settings().database_path
    url, connect_args = build_database_url(path)
    _engine = create_engine(url, connect_args=connect_args)
    _SessionLocal = sessionmaker(bind=_engine, autoflush=False, autocommit=False)

    from app.database import models as _models  # noqa: F401

    Base.metadata.create_all(bind=_engine)


def dispose_engine() -> None:
    """Close pooled connections. Safe to call when no engine exists."""
    global _engine, _SessionLocal
    if _engine is not None:
        _engine.dispose()
    _engine = None
    _SessionLocal = None


def get_engine() -> Engine | None:
    return _engine


def get_db() -> Generator[Session, None, None]:
    """Yield a session for request-scoped use."""
    if _SessionLocal is None:
        raise RuntimeError("Database is not initialized. Call init_db() first.")
    session = _SessionLocal()
    try:
        yield session
    finally:
        session.close()


def database_status() -> str:
    """Return ``ok`` when SQLite answers, otherwise ``unavailable``."""
    if _engine is None:
        return "unavailable"
    try:
        with _engine.connect() as connection:
            connection.execute(text("SELECT 1"))
        return "ok"
    except Exception:
        return "unavailable"
