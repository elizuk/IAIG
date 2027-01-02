"""Gather one company and instrument snapshot without running the analysis workflow."""

import logging
import re
from calendar import monthrange
from datetime import UTC, date, datetime, timedelta
from functools import lru_cache

from app.models.schemas import (
    CompanyIdentity,
    CompanyListing,
    AnalysisContext,
    DataIssue,
    InstrumentIdentity,
)
from app.observations import current_run
from app.services.company_catalog import CompanyCatalog, get_company_catalog
from app.services.financial_calculator import (
    calculate_annual_pe,
    calculate_cash_flow,
    calculate_financial_health,
    calculate_historical_performance,
    valuation_input_error,
)
from app.services.financial_facts import (
    normalize_diluted_eps,
    normalize_historical_facts,
    normalize_balance_sheet_facts,
)
from app.services.market_calculator import calculate_market_indicators
from app.tools.market_data import MarketDataClient, MarketDataUnavailable
from app.tools.sec_edgar import (
    FilingDocument,
    SecCatalogUnavailable,
    SecCompanyFactsUnavailable,
    SecEdgarClient,
    SecFilingsUnavailable,
)

logger = logging.getLogger(__name__)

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


def freshness_issues(as_of: date, annual_end: date, session: date | None) -> list[DataIssue]:
    """Warn on old current inputs only. Historical comparison years are intentional."""
    issues = []
    if session and (as_of - session).days > 7:
        issues.append(
            DataIssue(
                component="market",
                code="stale_price",
                period_end=session,
                message="Closing price is more than seven calendar days old.",
            )
        )
    year, month = divmod(annual_end.year * 12 + annual_end.month - 1 + 15, 12)
    deadline = date(year, month + 1, min(annual_end.day, monthrange(year, month + 1)[1]))
    if as_of > deadline:
        issues.append(
            DataIssue(
                component="financials",
                code="stale_annual",
                period_end=annual_end,
                message="Latest fiscal year ended more than 15 months ago.",
            )
        )
    return issues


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

    def gather(self, query: str, *, include_market_history: bool = False) -> AnalysisContext:
        """Resolve one listing and return its available data with any issues.

        Invalid input, an unknown listing, or ambiguity raises
        SnapshotLookupError. An unavailable catalog raises SecCatalogUnavailable.
        Instrument verification gates both provider calls. After verification,
        a failure in one provider leaves the other provider's data usable.
        """
        return self.gather_with_document(query, include_market_history=include_market_history)[0]

    def gather_with_document(
        self, query: str, *, include_market_history: bool = False
    ) -> tuple[AnalysisContext, FilingDocument | None]:
        """Return the snapshot and the same eligible 10-K used for cover verification."""
        logger.info("Snapshot started")
        try:
            snapshot, document = self._gather(query)
        except SnapshotLookupError as exc:
            logger.info("Snapshot lookup failed code=%s", exc.code)
            raise
        except SecCatalogUnavailable:
            logger.warning("Snapshot lookup failed code=catalog_unavailable")
            raise
        if include_market_history:
            self._add_market_history(snapshot)
        logger.info(
            "Snapshot finished cik=%s issues=%s",
            snapshot.company.cik,
            len(snapshot.issues),
        )
        return snapshot, document

    def _add_market_history(self, snapshot: AnalysisContext) -> None:
        instrument, price = snapshot.instrument, snapshot.closing_price
        if instrument is None or price is None:
            return
        end = price.session_date
        try:
            series = self._market.get_series(instrument.ticker, end - timedelta(days=399), end)
        except MarketDataUnavailable as exc:
            snapshot.issues.append(
                DataIssue(
                    component="market", code=exc.code, message=f"Daily history unavailable. {exc}"
                )
            )
            return

        code = "conflicting_market_history"
        if not series or not series.points:
            code = "no_market_history"
            message = "Massive returned no historical closing prices."
        elif not (series.ticker == instrument.ticker == price.ticker):
            message = "Historical ticker differs from the verified listing or observed close."
        elif series.currency != price.currency or series.adjusted is not True:
            message = "Historical currency or split adjustment is incompatible with the snapshot."
        elif series.points[-1].session_date != end:
            message = (
                f"Last historical session {series.points[-1].session_date} differs from {end}."
            )
        elif series.points[-1].close != price.close:
            message = (
                f"Adjusted close {series.points[-1].close} differs from observed close "
                f"{price.close} on {end}. Adjustment bases may differ."
            )
        else:
            snapshot.market_indicators = calculate_market_indicators(series)
            return
        snapshot.issues.append(
            DataIssue(component="market", code=code, message=message, period_end=end)
        )

    def _gather(self, query: str) -> tuple[AnalysisContext, FilingDocument | None]:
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
        snapshot = AnalysisContext(
            gathered_at=datetime.now(UTC),
            company=CompanyIdentity(cik=listing.cik, name=listing.name),
            listing=listing,
        )
        snapshot.annual_pe = calculate_annual_pe(snapshot, None, reason="Instrument not verified.")
        try:
            filings = self._sec.list_filings(listing.cik)
            filing = self._sec.latest_10k(filings)
            if filing is None:
                snapshot.issues.append(
                    DataIssue(
                        component="instrument",
                        code="no_annual_filing",
                        message="No original 10-K was found.",
                    )
                )
                return snapshot, None
            if trace := current_run.get():
                trace.filing = filing.model_dump(mode="json")
            document = self._sec.get_filing_document(filing)
            verification = document.verify_instrument(listing.ticker)
        except SecFilingsUnavailable as exc:
            snapshot.issues.append(
                DataIssue(component="instrument", code="filing_unavailable", message=str(exc))
            )
            return snapshot, None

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
            return snapshot, None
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
            return snapshot, None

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
            history = normalize_historical_facts(payload, filing, filings)
            snapshot.performance = calculate_historical_performance(history)
            for end, (facts, issues) in history.items():
                if end == filing.report_date:
                    snapshot.financial_facts = facts
                else:
                    snapshot.historical_facts[end] = facts
                for issue in issues:
                    issue.period_end = end
                    snapshot.issues.append(issue)
            snapshot.cash_flow = calculate_cash_flow(snapshot.financial_facts, filing.report_date)
            if any(issue.code == "ambiguous_filing" for issue in history[filing.report_date][1]):
                balances, limitations = [], {}
                reason = "Conflicting original annual filings."
            else:
                balances, limitations = normalize_balance_sheet_facts(payload, filing)
                eps, reason = normalize_diluted_eps(payload, filing)
            snapshot.financial_health = calculate_financial_health(
                balances, limitations, report_date=filing.report_date
            )
            if filing.cik != listing.cik:
                reason = "Filing issuer mismatch."

        splits = None
        price = snapshot.closing_price
        snapshot.issues.extend(
            freshness_issues(
                snapshot.gathered_at.date(),
                filing.report_date,
                price.session_date if price else None,
            )
        )
        reason = reason or valuation_input_error(snapshot, eps)
        if not reason and price and eps:
            try:
                splits = self._market.check_splits(price, eps.period_end)
            except MarketDataUnavailable as exc:
                reason = str(exc)
        snapshot.annual_pe = calculate_annual_pe(snapshot, eps, splits, reason)
        return snapshot, document


@lru_cache(maxsize=1)
def get_company_snapshot_service() -> CompanySnapshotService:
    return CompanySnapshotService(get_company_catalog(), SecEdgarClient(), MarketDataClient())
