"""Normalize USD income-statement facts from original SEC annual filings."""

from datetime import date
from decimal import Decimal

from app.models.schemas import DataIssue, Evidence, FinancialFact, FinancialMetric
from app.tools.sec_edgar import FilingReference

CONCEPTS: dict[FinancialMetric, tuple[str, ...]] = {
    "revenue": ("Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax", "SalesRevenueNet"),
    "net_income": ("NetIncomeLoss",),
    "operating_income": ("OperatingIncomeLoss",),
}


def _annual_amounts(concept: object, filing: FilingReference) -> set[tuple[date, int, Decimal]]:
    if not isinstance(concept, dict):
        return set()
    units = concept.get("units")
    rows = units.get("USD") if isinstance(units, dict) else None
    if not isinstance(rows, list):
        return set()

    amounts = set()
    for row in rows:
        if not isinstance(row, dict) or (
            row.get("accn") != filing.accession_number
            or row.get("form") != "10-K"
            or row.get("fp") != "FY"
            or row.get("filed") != filing.filed_on.isoformat()
            or row.get("end") != filing.report_date.isoformat()
            or type(row.get("fy")) is not int
            or type(row.get("val")) not in (int, Decimal)
        ):
            continue
        try:
            start = date.fromisoformat(row["start"])
        except (KeyError, TypeError, ValueError):
            continue
        value = Decimal(row["val"])
        # A full-year span both accommodates 52/53-week calendars and
        # excludes quarters ending on the annual reporting date.
        if 350 <= (filing.report_date - start).days <= 380 and value.is_finite():
            amounts.add((start, row["fy"], value))
    return amounts


def normalize_annual_facts(
    payload: dict, filing: FilingReference
) -> tuple[list[FinancialFact], list[DataIssue]]:
    """Return annual USD facts and issues for the selected original 10-K.

    Company Facts can repeat amounts in later filings. Filter by accession
    and reporting end date to keep the value and fiscal year tied to the
    same source. A conflicting amount for the selected tag is withheld.
    """
    namespace = payload["facts"].get("us-gaap")
    concepts = namespace if isinstance(namespace, dict) else {}
    facts = []
    issues = []
    for metric, tags in CONCEPTS.items():
        # Fall back to the next tag only when this one has no eligible rows.
        for tag in tags:
            amounts = _annual_amounts(concepts.get(tag), filing)
            if amounts:
                break
        if len(amounts) != 1:
            issues.append(DataIssue(
                component="financials",
                metric=metric,
                code="conflicting_facts" if amounts else "missing_fact",
                message="Expected one distinct USD amount for the selected annual filing.",
            ))
            continue
        ((start, fiscal_year, value),) = amounts
        facts.append(FinancialFact(
            metric=metric,
            value=value,
            unit="USD",
            period_start=start,
            period_end=filing.report_date,
            fiscal_year=fiscal_year,
            fiscal_period="FY",
            evidence=Evidence(
                source="SEC EDGAR Company Facts",
                url=filing.url,
                accession_number=filing.accession_number,
                filed_on=filing.filed_on,
                locator=f"Form 10-K · Item 8 · us-gaap:{tag}",
            ),
        ))

    if len({(fact.period_start, fact.fiscal_year) for fact in facts}) > 1:
        issues.append(DataIssue(
            component="financials",
            code="conflicting_periods",
            message="Financial metrics disagree on the fiscal period of the selected filing.",
        ))
        facts.clear()
    return facts, issues


def select_annual_filings(
    latest: FilingReference, filings: list[FilingReference]
) -> dict[date, FilingReference | None]:
    """Keep up to three report dates, newest first. None marks a disputed date."""
    if latest.form != "10-K":
        raise ValueError("The starting filing must be an original 10-K.")

    periods: dict[date, FilingReference | None] = {latest.report_date: latest}
    for filing in filings:
        if (
            filing.form != "10-K"
            or filing.cik != latest.cik
            or filing.report_date > latest.report_date
        ):
            continue
        end = filing.report_date
        if end not in periods:
            periods[end] = filing
        elif periods[end] != filing:
            periods[end] = None

    return {end: periods[end] for end in sorted(periods, reverse=True)[:3]}


def normalize_historical_facts(
    payload: dict, latest: FilingReference, filings: list[FilingReference]
) -> dict[date, tuple[list[FinancialFact], list[DataIssue]]]:
    """Group original facts and issues by report date, including incomplete periods."""
    history = {}
    newer_end = None
    for end, filing in select_annual_filings(latest, filings).items():
        if filing is None:
            facts = []
            issues = [DataIssue(
                component="financials",
                code="ambiguous_filing",
                message="Multiple distinct original 10-K references for this reporting date.",
            )]
        else:
            facts, issues = normalize_annual_facts(payload, filing)

        if newer_end is not None:
            newer_facts, _ = history[newer_end]
            consecutive = 350 <= (newer_end - end).days <= 380
            if newer_facts:
                consecutive = consecutive and (newer_facts[0].period_start - end).days == 1
            if facts and newer_facts:
                consecutive = consecutive and newer_facts[0].fiscal_year == facts[0].fiscal_year + 1
            if not consecutive:
                issues.append(DataIssue(
                    component="financials",
                    code="nonconsecutive_periods",
                    message=f"Periods ending {end} and {newer_end} are not consecutive fiscal years.",
                ))
        history[end] = facts, issues
        newer_end = end
    return history
