"""Process logging shared by FastAPI and the CLI.

Log messages may include operation names, tickers, CIKs, error codes, model
settings, latency and token counts. They must not include API keys,
authorization headers, SEC contact details or prompt and completion text.
"""

import logging

LOG_FORMAT = "%(asctime)s %(levelname)s %(name)s %(message)s"
_CONFIGURED = False


def configure_logging(level: str | None = None) -> None:
    """Set the application logger level. Safe to call more than once."""
    global _CONFIGURED
    resolved = (level or "INFO").strip().upper() or "INFO"
    if resolved not in logging.getLevelNamesMapping():
        resolved = "INFO"

    app_logger = logging.getLogger("app")
    app_logger.setLevel(resolved)
    if not _CONFIGURED and not logging.getLogger().handlers:
        logging.basicConfig(level=resolved, format=LOG_FORMAT)
    _CONFIGURED = True


def presence(value: str) -> str:
    """Return whether a secret or provider setting is present, never its value."""
    return "configured" if value.strip() else "missing"
