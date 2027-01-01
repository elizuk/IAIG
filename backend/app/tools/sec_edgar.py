"""SEC EDGAR client for listed companies and filings."""

import logging
import re
from datetime import date
from decimal import Decimal
from typing import Literal

import httpx
from bs4 import BeautifulSoup
from pydantic import BaseModel, Field, HttpUrl

from app.config import get_settings
from app.models.schemas import CompanyListing, Evidence, InstrumentVerification
from app.tools.http import get as provider_get

COMPANY_CATALOG_URL = "https://www.sec.gov/files/company_tickers_exchange.json"
SUBMISSIONS_URL = "https://data.sec.gov/submissions"
COMPANY_FACTS_URL = "https://data.sec.gov/api/xbrl/companyfacts"
FILINGS_ARCHIVE_URL = "https://www.sec.gov/Archives/edgar/data"
logger = logging.getLogger(__name__)


class SecCatalogUnavailable(RuntimeError):
    """The SEC company catalog could not be loaded or validated."""


class SecFilingsUnavailable(RuntimeError):
    """SEC filing metadata or a filing document could not be loaded or validated."""


class SecCompanyFactsUnavailable(RuntimeError):
    """Company Facts could not be fetched or associated with the requested CIK."""


class FilingReference(BaseModel):
    """A periodic SEC filing with its publication date, reporting date, and document URL."""

    cik: str = Field(pattern=r"^[0-9]{10}$")
    form: Literal["10-K", "10-Q"]
    accession_number: str = Field(pattern=r"^[0-9]{10}-[0-9]{2}-[0-9]{6}$")
    filed_on: date
    report_date: date
    url: HttpUrl


def verify_instrument_type(
    html: str,
    *,
    ticker: str,
    filing_url: str,
    accession_number: str,
    filed_on: date | None = None,
) -> InstrumentVerification:
    """Classify a security title from filing HTML and retain its cover evidence.

    The snapshot service also checks the returned incorporation jurisdiction
    and exchange before treating the listing as eligible.
    """
    symbol = ticker.strip().upper()
    rows: dict[str, dict[str, set[str]]] = {}
    jurisdiction_field = "dei:entityincorporationstatecountrycode"
    fields = {
        "dei:tradingsymbol",
        "dei:security12btitle",
        "dei:securityexchangename",
        jurisdiction_field,
    }
    jurisdictions = set()

    # iXBRL tags for one listing share a contextRef even when they are far apart in the HTML.
    for tag in BeautifulSoup(html, "html.parser").find_all("ix:nonnumeric"):
        field = tag.get("name", "").lower()
        context = tag.get("contextref")
        if not context or field not in fields:
            continue
        value = " ".join(tag.get_text(" ", strip=True).split())
        if not value:
            continue
        if field == jurisdiction_field:
            # Incorporation is issuer-level and can use a separate context.
            jurisdictions.add(value)
        else:
            # Collapse identical tags while preserving conflicting values for validation.
            rows.setdefault(context, {}).setdefault(field, set()).add(value)

    matching_contexts = []
    for context, row in rows.items():
        symbols = {value.upper().replace(".", "-") for value in row.get("dei:tradingsymbol", ())}
        if symbol.replace(".", "-") in symbols:
            if len(symbols) != 1:
                return InstrumentVerification(ticker=symbol, status="unconfirmed")
            matching_contexts.append(context)

    # A filing can reuse the equity symbol for separately registered notes.
    # Exclude only complete, unambiguous debt rows on the same exchange.
    if len(matching_contexts) > 1:
        exchanges = [rows[c].get("dei:securityexchangename", set()) for c in matching_contexts]
        if len(exchanges[0]) == 1 and all(e == exchanges[0] for e in exchanges):
            for key in matching_contexts.copy():
                titles = rows[key].get("dei:security12btitle", set())
                if len(titles) == 1 and re.fullmatch(
                    r"\d+(?:\.\d+)?% (?:notes|bonds|debentures) due \d{4}", next(iter(titles)), re.I
                ):
                    matching_contexts.remove(key)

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
    if re.search(
        r"\b(?:preferred|preference|depositary|depository|warrants?|rights?|units?|"
        r"notes?|bonds?|debentures?|adr|ads|etf|fund)\b",
        title_key,
    ):
        status = "unsupported"
    elif re.search(r"\b(?:common stock|common shares|ordinary shares)\b", title_key):
        status = "confirmed"
        instrument_type = "common_stock"

    return InstrumentVerification(
        ticker=symbol,
        exchange=exchange,
        status=status,
        instrument_type=instrument_type,
        single_common_class=bool(
            re.fullmatch(
                r"common (?:stock|shares)(?:,? (?:\$ ?[0-9.]+|no) par value(?: per share)?)?",
                title_key,
            )
            and all(
                other == context
                or (
                    entry.get("dei:security12btitle")
                    and all(
                        re.search(r"\b(?:notes?|bonds?|debentures?)\b", name, re.I)
                        for name in entry["dei:security12btitle"]
                    )
                )
                for other, entry in rows.items()
            )
        ),
        security_title=title,
        incorporation_jurisdiction=next(iter(jurisdictions)) if len(jurisdictions) == 1 else None,
        evidence=Evidence(
            source="SEC EDGAR",
            url=filing_url,
            accession_number=accession_number,
            filed_on=filed_on,
            locator=(
                f"Cover page · {symbol} · dei:Security12bTitle · contextRef={context}"
                + (" · dei:EntityIncorporationStateCountryCode" if len(jurisdictions) == 1 else "")
            ),
        ),
    )


class FilingDocument(BaseModel):
    """The selected primary document, kept outside the serialized snapshot."""

    filing: FilingReference
    html: str = Field(repr=False)

    def verify_instrument(self, ticker: str) -> InstrumentVerification:
        return verify_instrument_type(
            self.html,
            ticker=ticker,
            filing_url=str(self.filing.url),
            accession_number=self.filing.accession_number,
            filed_on=self.filing.filed_on,
        )


class SecEdgarClient:
    """Read public EDGAR data with the configured SEC contact header."""

    def __init__(self, user_agent: str | None = None) -> None:
        self.user_agent = user_agent if user_agent is not None else get_settings().sec_user_agent

    def get_company_facts(self, cik: str) -> dict:
        """Fetch Company Facts for a ten-digit CIK and verify the response identity.

        Keep the provider's nested facts and units intact for normalization.
        Decode fractional values as Decimal to preserve precision.
        """
        if not re.fullmatch(r"[0-9]{10}", cik):
            raise ValueError("An SEC CIK must contain exactly ten digits.")

        try:
            response = provider_get(
                f"{COMPANY_FACTS_URL}/CIK{cik}.json",
                headers={"User-Agent": self.user_agent},
                timeout=10.0,
            )
            response.raise_for_status()
            payload = response.json(parse_float=Decimal)
            if (
                not isinstance(payload, dict)
                or type(payload.get("cik")) is not int
                or payload["cik"] != int(cik)
                or not isinstance(payload.get("facts"), dict)
            ):
                raise ValueError("Invalid SEC Company Facts document.")
        except (httpx.HTTPError, ValueError) as exc:
            logger.warning(
                "SEC request failed operation=company_facts error=%s", type(exc).__name__
            )
            raise SecCompanyFactsUnavailable("Could not load SEC Company Facts.") from exc
        return payload

    def list_companies(self) -> tuple[CompanyListing, ...]:
        """Load exchange listings, skipping invalid rows in a valid SEC catalog."""
        try:
            response = provider_get(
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
            logger.warning("SEC request failed operation=catalog error=%s", type(exc).__name__)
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
            except IndexError, ValueError:
                skipped_rows += 1
                continue
            listings.append(listing)

        if skipped_rows:
            logger.warning("Skipped %d invalid rows in the SEC company catalog.", skipped_rows)
        if not listings:
            raise SecCatalogUnavailable("The SEC company catalog has no exchange listings.")
        return tuple(listings)

    def list_filings(self, cik: str) -> list[FilingReference]:
        """Read 10-K and 10-Q metadata from the registrant's recent SEC submissions."""
        if not re.fullmatch(r"[0-9]{10}", cik):
            raise ValueError("An SEC CIK must contain exactly ten digits.")

        try:
            response = provider_get(
                f"{SUBMISSIONS_URL}/CIK{cik}.json",
                headers={"User-Agent": self.user_agent},
                timeout=10.0,
            )
            response.raise_for_status()
            recent = response.json()["filings"]["recent"]
            columns = (
                recent["form"],
                recent["accessionNumber"],
                recent["filingDate"],
                recent["reportDate"],
                recent["primaryDocument"],
            )
            if any(not isinstance(column, list) for column in columns):
                raise ValueError("SEC submissions columns must be arrays.")

            filings = []
            # SEC stores each field as a column. Fail if the column lengths do not match.
            for form, accession_number, filed_on, report_date, document in zip(
                *columns, strict=True
            ):
                if form not in ("10-K", "10-Q"):
                    continue
                if not isinstance(accession_number, str):
                    raise ValueError("Invalid filing accession number.")
                if not isinstance(document, str) or not re.fullmatch(
                    r"[A-Za-z0-9][A-Za-z0-9._-]*\.html?", document, re.IGNORECASE
                ):
                    raise ValueError("Invalid primary document filename.")

                # EDGAR archive paths omit the leading CIK zeros and accession dashes.
                accession_directory = accession_number.replace("-", "")
                url = f"{FILINGS_ARCHIVE_URL}/{int(cik)}/{accession_directory}/{document}"
                filing = FilingReference(
                    cik=cik,
                    form=form,
                    accession_number=accession_number,
                    filed_on=filed_on,
                    report_date=report_date,
                    url=url,
                )
                filings.append(filing)
        except (httpx.HTTPError, KeyError, TypeError, ValueError) as exc:
            logger.warning("SEC request failed operation=filings error=%s", type(exc).__name__)
            raise SecFilingsUnavailable("Could not load SEC filing metadata.") from exc

        return filings

    def get_latest_10k(self, cik: str) -> FilingReference | None:
        """Select the most recently filed original 10-K from the recent submissions."""
        return self.latest_10k(self.list_filings(cik))

    @staticmethod
    def latest_10k(filings: list[FilingReference]) -> FilingReference | None:
        annual_filings = (filing for filing in filings if filing.form == "10-K")
        return max(annual_filings, key=lambda filing: filing.filed_on, default=None)

    def verify_filing_instrument(
        self, filing: FilingReference, *, ticker: str
    ) -> InstrumentVerification:
        """Download the selected filing and verify the ticker against its cover page."""
        return self.get_filing_document(filing).verify_instrument(ticker)

    def get_filing_document(self, filing: FilingReference) -> FilingDocument:
        document_url = str(filing.url)
        try:
            response = provider_get(
                document_url, headers={"User-Agent": self.user_agent}, timeout=10.0
            )
            response.raise_for_status()
        except httpx.HTTPError as exc:
            logger.warning(
                "SEC request failed operation=filing_document error=%s", type(exc).__name__
            )
            raise SecFilingsUnavailable("Could not load the SEC filing document.") from exc

        return FilingDocument(filing=filing, html=response.text)
