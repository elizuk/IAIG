"""Normalize USD income-statement facts from the selected SEC annual filing."""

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
