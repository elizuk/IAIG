"""Resolve names and symbols using a cached SEC listing catalog."""

import re
from functools import lru_cache
from threading import Lock
from time import monotonic

from app.models.schemas import CompanyListing
from app.tools.sec_edgar import SecCatalogUnavailable, SecEdgarClient

CATALOG_REFRESH_SECONDS = 24 * 60 * 60
CATALOG_RETRY_SECONDS = 60
COMPANY_SUFFIXES = {
    "co",
    "corp",
    "corporation",
    "inc",
    "incorporated",
    "llc",
    "ltd",
    "limited",
    "plc",
}


def _name_key(name: str) -> str:
    """Build a name key without punctuation or trailing legal suffixes."""
    words = re.findall(r"[^\W_]+", name.casefold())
    while len(words) > 1 and words[-1] in COMPANY_SUFFIXES:
        words.pop()
    return " ".join(words)


def _ticker_key(ticker: str) -> str:
    """Allow dot and dash spellings when comparing symbols in the SEC catalog."""
    return ticker.upper().replace(".", "-")


class CompanyCatalog:
    """Lookup service with an in-memory SEC catalog refreshed on demand."""

    def __init__(self, client: SecEdgarClient) -> None:
        self._client = client
        self._listings: tuple[CompanyListing, ...] = ()
        self._refresh_at = 0.0
        self._refresh_failed = False
        self._lock = Lock()

    def _catalog(self) -> tuple[tuple[CompanyListing, ...], bool]:
        """Return the cached listings and whether their last refresh failed."""
        # Serialize refreshes so simultaneous lookups share one SEC request.
        with self._lock:
            if monotonic() >= self._refresh_at:
                try:
                    self._listings = self._client.list_companies()
                except SecCatalogUnavailable:
                    # Preserve the last successful response and retry after the cooldown.
                    self._refresh_failed = True
                    self._refresh_at = monotonic() + CATALOG_RETRY_SECONDS
                else:
                    self._refresh_failed = False
                    self._refresh_at = monotonic() + CATALOG_REFRESH_SECONDS
            if not self._listings:
                raise SecCatalogUnavailable("The SEC company catalog is temporarily unavailable.")
            return self._listings, self._refresh_failed

    def matches(self, query: str) -> list[CompanyListing]:
        """Return all listings at the best matching tier.

        Try exact ticker, normalized exact name, then whole-word name match.
        Keeping all matches lets the caller distinguish share classes.
        """
        listings, refresh_failed = self._catalog()
        ticker = _ticker_key(query.strip())
        ticker_matches = [listing for listing in listings if _ticker_key(listing.ticker) == ticker]
        if ticker_matches:
            return ticker_matches

        name = _name_key(query)
        exact = []
        partial = []
        for listing in listings:
            key = _name_key(listing.name)
            if key == name:
                exact.append(listing)
            elif name and f" {name} " in f" {key} ":
                partial.append(listing)

        matches = exact or partial
        # A miss in the old copy may be a listing added since the last refresh.
        if not matches and refresh_failed:
            raise SecCatalogUnavailable(
                "Could not refresh the SEC company catalog. Try the search again later."
            )
        return matches


@lru_cache(maxsize=1)
def get_company_catalog() -> CompanyCatalog:
    """Reuse a process-local catalog instance across API requests."""
    return CompanyCatalog(SecEdgarClient())
