"""Gather one company and instrument snapshot without running the analysis workflow."""

import re
from datetime import UTC, datetime
from functools import lru_cache

from app.models.schemas import (
    CompanyIdentity,
    CompanyListing,
    CompanySnapshot,
    DataIssue,
    InstrumentIdentity,
)
from app.services.company_catalog import CompanyCatalog, get_company_catalog
from app.services.financial_calculator import (
    calculate_annual_pe,
    calculate_cash_flow,
    calculate_financial_health,
    valuation_input_error,
)
from app.services.financial_facts import (
    normalize_diluted_eps,
    normalize_annual_facts,
    normalize_balance_sheet_facts,
)
from app.tools.market_data import MarketDataClient, MarketDataUnavailable
from app.tools.sec_edgar import SecCompanyFactsUnavailable, SecEdgarClient, SecFilingsUnavailable

US_JURISDICTIONS = set(
    "AL AK AZ AR CA CO CT DE DC FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV "
    "NH NJ NM NY NC ND OH OK OR PA RI SC SD TN TX UT VT VA WA WV WI WY".lower().split()
) | set(
    (
        "Alabama|Alaska|Arizona|Arkansas|California|Colorado|Connecticut|Delaware|District of Columbia|"
        "Florida|Georgia|Hawaii|Idaho|Illinois|Indiana|Iowa|Kansas|Kentucky|Louisiana|Maine|Maryland|"
        "Massachusetts|Michigan|Minnesota|Mississippi|Missouri|Montana|Nebraska|Nevada|New Hampshire|"
        "New Jersey|New Mexico|New York|North Carolina|North Dakota|Ohio|Oklahoma|Oregon|Pennsylvania|"
        "Rhode Island|South Carolina|South Dakota|Tennessee|Texas|Utah|Vermont|Virginia|Washington|"
        "West Virginia|Wisconsin|Wyoming"
    )
    .lower()
    .split("|")
)

EXCHANGE_NAMES = {
    "the new york stock exchange": "nyse",
    "new york stock exchange": "nyse",
    "new york stock exchange llc": "nyse",
    "nyse american llc": "nyse american",
    "nyse arca, inc.": "nyse arca",
    "cboe bzx exchange, inc.": "cboe",
}

NASDAQ_LISTING_NAME = re.compile(
    r"(?:the )?nasdaq(?: (?:stock market(?:,? llc)?|(?:global(?: select)?|capital) market))?"
)


def _exchange_key(exchange: str) -> str:
    key = " ".join(exchange.casefold().split())
    # Nasdaq also operates separate exchanges such as Nasdaq BX and Nasdaq Stockholm.
    if NASDAQ_LISTING_NAME.fullmatch(key):
        return "nasdaq"
    return EXCHANGE_NAMES.get(key, key)


class SnapshotLookupError(ValueError):
    """The input did not resolve to exactly one usable catalog entry."""

    def __init__(self, code: str, message: str, matches: tuple[CompanyListing, ...] = ()) -> None:
        super().__init__(message)
        self.code = code
        self.matches = matches


class CompanySnapshotService:
    """Share the same acquisition path between FastAPI and the CLI."""

    def __init__(
        self, catalog: CompanyCatalog, sec: SecEdgarClient, market: MarketDataClient
    ) -> None:
        self._catalog = catalog
        self._sec = sec
        self._market = market

    def gather(self, query: str) -> CompanySnapshot:
        """Resolve one listing and return its available data with any issues.

        Invalid input, an unknown listing, or ambiguity raises
        SnapshotLookupError. An unavailable catalog raises SecCatalogUnavailable.
        Instrument verification gates both provider calls. After verification,
        a failure in one provider leaves the other provider's data usable.
        """
        query = query.strip()
        if not 1 <= len(query) <= 200:
            raise SnapshotLookupError(
                "invalid_query", "Enter a company name or ticker of 1–200 characters."
            )
        matches = self._catalog.matches(query)
        if not matches:
            raise SnapshotLookupError(
                "unknown_listing", "No exchange listing matched in the SEC catalog."
            )
        if len(matches) > 1:
            raise SnapshotLookupError(
                "ambiguous_listing",
                "Multiple exchange listings match. Enter a ticker.",
                tuple(matches[:10]),
            )

        listing = matches[0]
        snapshot = CompanySnapshot(
            gathered_at=datetime.now(UTC),
            company=CompanyIdentity(cik=listing.cik, name=listing.name),
            listing=listing,
        )
        snapshot.annual_pe = calculate_annual_pe(snapshot, None, reason="Instrument not verified.")
        try:
            filing = self._sec.get_latest_10k(listing.cik)
            if filing is None:
                snapshot.issues.append(
                    DataIssue(
                        component="instrument",
                        code="no_annual_filing",
                        message="No original 10-K was found.",
                    )
                )
                return snapshot
            verification = self._sec.verify_filing_instrument(filing, ticker=listing.ticker)
        except SecFilingsUnavailable as exc:
            snapshot.issues.append(
                DataIssue(component="instrument", code="filing_unavailable", message=str(exc))
            )
            return snapshot

        snapshot.instrument_verification = verification
        # A confirmed cover title still needs issuer and exchange checks.
        jurisdiction = verification.incorporation_jurisdiction
        if verification.status == "unsupported" or (
            jurisdiction and jurisdiction.casefold() not in US_JURISDICTIONS
        ):
            snapshot.issues.append(
                DataIssue(
                    component="instrument",
                    code="unsupported_instrument",
                    message="UC1 requires common stock of a company incorporated in a US state or DC.",
                )
            )
            return snapshot
        if (
            verification.status != "confirmed"
            or not jurisdiction
            or not verification.exchange
            or _exchange_key(verification.exchange) != _exchange_key(listing.exchange)
        ):
            snapshot.issues.append(
                DataIssue(
                    component="instrument",
                    code="unconfirmed_instrument",
                    message="The 10-K did not confirm common stock, US incorporation and the catalog exchange.",
                )
            )
            return snapshot

        snapshot.instrument = InstrumentIdentity(
            ticker=listing.ticker, exchange=listing.exchange, instrument_type="common_stock"
        )
        try:
            snapshot.closing_price = self._market.get_previous_close(listing.ticker)
        except MarketDataUnavailable as exc:
            snapshot.issues.append(DataIssue(component="market", code=exc.code, message=str(exc)))
        else:
            if snapshot.closing_price is None:
                snapshot.issues.append(
                    DataIssue(
                        component="market",
                        code="no_price",
                        message="Massive returned no closing price for this ticker.",
                    )
                )

        eps = None
        reason = "Company Facts unavailable for annual diluted EPS."
        try:
            payload = self._sec.get_company_facts(listing.cik)
        except SecCompanyFactsUnavailable as exc:
            snapshot.issues.append(
                DataIssue(
                    component="financials", code="company_facts_unavailable", message=str(exc)
                )
            )
        else:
            snapshot.financial_facts, issues = normalize_annual_facts(payload, filing)
            snapshot.issues.extend(issues)
            snapshot.cash_flow = calculate_cash_flow(snapshot.financial_facts, filing.report_date)
            balances, limitations = normalize_balance_sheet_facts(payload, filing)
            snapshot.financial_health = calculate_financial_health(
                balances, limitations, report_date=filing.report_date
            )
            eps, reason = normalize_diluted_eps(payload, filing)
            if filing.cik != listing.cik:
                reason = "Filing issuer mismatch."

        splits = None
        price = snapshot.closing_price
        reason = reason or valuation_input_error(snapshot, eps)
        if not reason and price and eps:
            try:
                splits = self._market.check_splits(price, eps.period_end)
            except MarketDataUnavailable as exc:
                reason = str(exc)
        snapshot.annual_pe = calculate_annual_pe(snapshot, eps, splits, reason)
        return snapshot


@lru_cache(maxsize=1)
def get_company_snapshot_service() -> CompanySnapshotService:
    return CompanySnapshotService(get_company_catalog(), SecEdgarClient(), MarketDataClient())
