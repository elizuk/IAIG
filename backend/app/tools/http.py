"""Bounded retries for transient SEC and Massive HTTP failures."""

import logging
import time

import httpx

logger = logging.getLogger(__name__)

PROVIDER_MAX_ATTEMPTS = 3
PROVIDER_RETRY_BACKOFF_SECONDS = 0.2
TRANSIENT_STATUS_CODES = frozenset({429, 500, 502, 503, 504})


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
