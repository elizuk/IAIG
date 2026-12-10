"""SEC EDGAR client for listed companies and filings."""

import logging
import re

import httpx
from bs4 import BeautifulSoup
from pydantic import BaseModel

from app.config import get_settings
from app.models.schemas import CompanyListing, Evidence, InstrumentVerification

COMPANY_CATALOG_URL = "https://www.sec.gov/files/company_tickers_exchange.json"
logger = logging.getLogger(__name__)


class SecCatalogUnavailable(RuntimeError):
    """The SEC company catalog could not be loaded or validated."""


class FilingReference(BaseModel):
    """Placeholder reference for the planned SEC submissions lookup."""

    subject: str
    form: str
    url: str | None = None


def verify_instrument_type(
    html: str, *, ticker: str, filing_url: str, accession_number: str
) -> InstrumentVerification:
    """Classify a ticker from SEC filing HTML already provided by the caller."""
    symbol = ticker.strip().upper()
    rows: dict[str, dict[str, set[str]]] = {}
    fields = {"dei:tradingsymbol", "dei:security12btitle", "dei:securityexchangename"}

    # iXBRL tags for one listing share a contextRef even when they are far apart in the HTML.
    for tag in BeautifulSoup(html, "html.parser").find_all("ix:nonnumeric"):
        field = tag.get("name", "").lower()
        context = tag.get("contextref")
        if context and field in fields:
            value = " ".join(tag.get_text(" ", strip=True).split())
            if value:
                # Collapse identical tags while preserving conflicting values for validation.
                rows.setdefault(context, {}).setdefault(field, set()).add(value)

    matching_contexts = [
        context for context, row in rows.items()
        if row.get("dei:tradingsymbol") == {symbol}
    ]
    # A missing or ambiguous context cannot establish an instrument type.
    if len(matching_contexts) != 1:
        return InstrumentVerification(ticker=symbol, status="unconfirmed")

    context = matching_contexts[0]
    row = rows[context]
    titles = row.get("dei:security12btitle", set())
    exchanges = row.get("dei:securityexchangename", set())
    if len(titles) != 1 or len(exchanges) != 1:
        return InstrumentVerification(ticker=symbol, status="unconfirmed")

    (title,) = titles
    (exchange,) = exchanges
    title_key = title.casefold()

    # Check exclusions first. A depositary security can mention common stock.
    status = "unconfirmed"
    instrument_type = None
    if re.search(r"\b(?:preferred|preference|depositary)\b", title_key):
        status = "unsupported"
    elif re.search(r"\b(?:common stock|common shares|ordinary shares)\b", title_key):
        status = "confirmed"
        instrument_type = "common_stock"

    return InstrumentVerification(
        ticker=symbol,
        exchange=exchange,
        status=status,
        instrument_type=instrument_type,
        security_title=title,
        evidence=Evidence(
            source="SEC EDGAR",
            url=filing_url,
            accession_number=accession_number,
            locator=f"Cover page · {symbol} · dei:Security12bTitle · contextRef={context}",
        ),
    )


class SecEdgarClient:
    """Read public EDGAR data with the configured SEC contact header."""

    def __init__(self, user_agent: str | None = None) -> None:
        self.user_agent = user_agent if user_agent is not None else get_settings().sec_user_agent

    def list_companies(self) -> tuple[CompanyListing, ...]:
        """Load exchange listings, skipping invalid rows in a valid SEC catalog."""
        try:
            response = httpx.get(
                COMPANY_CATALOG_URL, headers={"User-Agent": self.user_agent}, timeout=10.0
            )
            response.raise_for_status()
            payload = response.json()
            # SEC supplies the column order separately from the rows.
            fields = payload["fields"]
            rows = payload["data"]
            if not isinstance(fields, list) or not isinstance(rows, list):
                raise ValueError("SEC catalog fields and data must be arrays.")
            cik_index = fields.index("cik")
            name_index = fields.index("name")
            ticker_index = fields.index("ticker")
            exchange_index = fields.index("exchange")
        except (httpx.HTTPError, KeyError, TypeError, ValueError) as exc:
            raise SecCatalogUnavailable("Could not load the SEC company catalog.") from exc

        listings = []
        skipped_rows = 0
        # A bad listing should not make the rest of the catalog unavailable.
        for row in rows:
            try:
                if not isinstance(row, list):
                    raise ValueError("SEC catalog rows must be arrays.")
                exchange = row[exchange_index]
                if exchange is None or exchange == "":
                    continue
                if isinstance(exchange, str) and exchange.casefold() == "otc":
                    continue
                listing = CompanyListing(
                    # The catalog sends numeric CIKs. EDGAR API paths use ten digits.
                    cik=str(row[cik_index]).zfill(10),
                    name=row[name_index],
                    ticker=row[ticker_index],
                    exchange=exchange,
                )
            except (IndexError, ValueError):
                skipped_rows += 1
                continue
            listings.append(listing)

        if skipped_rows:
            logger.warning("Skipped %d invalid rows in the SEC company catalog.", skipped_rows)
        if not listings:
            raise SecCatalogUnavailable("The SEC company catalog has no exchange listings.")
        return tuple(listings)

    def list_filings(self, subject: str) -> list[FilingReference]:
        """Planned entry point for retrieving a company's filing metadata."""
        raise NotImplementedError("SEC EDGAR retrieval is not implemented yet.")
