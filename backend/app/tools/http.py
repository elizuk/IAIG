"""Provider HTTP helpers. Only SEC and Massive GET requests use retries."""

import logging
import time

import httpx

logger = logging.getLogger(__name__)

PROVIDER_MAX_ATTEMPTS = 3
PROVIDER_RETRY_BACKOFF_SECONDS = 0.2
TRANSIENT_STATUS_CODES = frozenset({429, 500, 502, 503, 504})


def openai_error_code(response: httpx.Response) -> str:
    """Return only known codes. Provider messages can contain request data."""
    status = response.status_code
    if status == 401:
        return "invalid_api_key"
    try:
        body = response.json()
    except ValueError:
        body = None
    error = body.get("error") if isinstance(body, dict) else None
    codes = (error.get("code"), error.get("type")) if isinstance(error, dict) else ()
    if status == 404 and any(
        code in ("model_not_found", "model_retired", "model_deprecated", "model_unavailable")
        for code in codes
    ):
        return "model_unavailable"
    if status == 429:
        return "insufficient_quota" if "insufficient_quota" in codes else "rate_limited"
    return "provider_error"


def get(url: str, **kwargs) -> httpx.Response:
    """GET a provider URL, retrying timeouts, connection errors and transient statuses."""
    for attempt in range(1, PROVIDER_MAX_ATTEMPTS + 1):
        try:
            response = httpx.get(url, **kwargs)
        except (httpx.TimeoutException, httpx.NetworkError) as exc:
            if attempt == PROVIDER_MAX_ATTEMPTS:
                raise
            logger.warning(
                "Provider request retry attempt=%s error=%s",
                attempt,
                type(exc).__name__,
            )
            time.sleep(PROVIDER_RETRY_BACKOFF_SECONDS * attempt)
            continue

        if response.status_code in TRANSIENT_STATUS_CODES and attempt < PROVIDER_MAX_ATTEMPTS:
            logger.warning(
                "Provider request retry attempt=%s status=%s",
                attempt,
                response.status_code,
            )
            time.sleep(PROVIDER_RETRY_BACKOFF_SECONDS * attempt)
            continue
        return response

    raise RuntimeError("Provider request retries were exhausted.")
