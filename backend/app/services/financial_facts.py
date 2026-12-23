"""Normalize USD financial facts from original SEC annual filings."""

from datetime import date
from decimal import Decimal

from app.models.schemas import (
    BalanceSheetFact,
    BalanceSheetMetric,
    DataIssue,
    Evidence,
    FinancialFact,
    FinancialMetric,
)
from app.tools.sec_edgar import FilingReference

CONCEPTS: dict[FinancialMetric, tuple[str, ...]] = {
    "revenue": (
        "Revenues",
        "RevenueFromContractWithCustomerExcludingAssessedTax",
        "SalesRevenueNet",
    ),
    "net_income": ("NetIncomeLoss",),
    "operating_income": ("OperatingIncomeLoss",),
    "operating_cash_flow": ("NetCashProvidedByUsedInOperatingActivities",),
    "capital_expenditure": ("PaymentsToAcquirePropertyPlantAndEquipment",),
}

BALANCE_SHEET_CONCEPTS: dict[BalanceSheetMetric, str] = {
    "total_assets": "Assets",
    "current_assets": "AssetsCurrent",
    "total_liabilities": "Liabilities",
    "current_liabilities": "LiabilitiesCurrent",
    "shareholders_equity": "StockholdersEquity",
    "cash_and_cash_equivalents": "CashAndCashEquivalentsAtCarryingValue",
    "short_term_borrowings": "ShortTermBorrowings",
    "commercial_paper": "CommercialPaper",
    "long_term_debt_current": "LongTermDebtCurrent",
    "long_term_debt_noncurrent": "LongTermDebtNoncurrent",
}


def _instant_amounts(concept: object, filing: FilingReference) -> set[tuple[int | None, Decimal]]:
    units = concept.get("units") if isinstance(concept, dict) else None
    rows = units.get("USD") if isinstance(units, dict) else None
    if not isinstance(rows, list):
        return set()

    amounts = set()
    for row in rows:
        if not isinstance(row, dict) or (
            "start" in row
            or row.get("accn") != filing.accession_number
            or row.get("filed") != filing.filed_on.isoformat()
            or row.get("end") != filing.report_date.isoformat()
            or row.get("form") != "10-K"
            or row.get("fp") != "FY"
            or type(row.get("val")) not in (int, Decimal)
        ):
            continue
        value = Decimal(row["val"])
        if value.is_finite():
            year = row.get("fy")
            amounts.add((year if type(year) is int else None, value))
    return amounts


def normalize_balance_sheet_facts(
    payload: dict, filing: FilingReference
) -> tuple[list[BalanceSheetFact], dict[BalanceSheetMetric, str]]:
    """Return original balances and metric-specific limitations for one selected 10-K."""
    if filing.form != "10-K":
        raise ValueError("Balance sheet normalization requires an original 10-K.")
    namespace = payload["facts"].get("us-gaap")
    concepts = namespace if isinstance(namespace, dict) else {}
    facts = []
    issues: dict[BalanceSheetMetric, str] = {}
    for metric, tag in BALANCE_SHEET_CONCEPTS.items():
        amounts = _instant_amounts(concepts.get(tag), filing)
        if not amounts:
            # Commercial paper is optional detail, never a proxy for all short-term debt.
            if metric != "commercial_paper":
                issues[metric] = f"Missing annual USD balance for {tag}."
            continue
        if len(amounts) > 1:
            issues[metric] = f"Conflicting balances or fiscal years for {tag}."
            continue
        ((year, value),) = amounts
        if value < 0 and metric != "shareholders_equity":
            issues[metric] = f"Invalid negative balance for {tag}."
            continue
        facts.append(
            BalanceSheetFact(
                metric=metric,
                value=value,
                unit="USD",
                report_date=filing.report_date,
                fiscal_year=year,
                evidence=Evidence(
                    source="SEC EDGAR Company Facts",
                    url=filing.url,
                    accession_number=filing.accession_number,
                    filed_on=filing.filed_on,
                    locator=f"Form 10-K · Item 8 · us-gaap:{tag}",
                ),
            )
        )

    balances = {fact.metric: fact for fact in facts}
    paper = balances.get("commercial_paper")
    short = balances.get("short_term_borrowings")
    if paper and short and paper.value > short.value:
        issues["short_term_borrowings"] = "Commercial paper exceeds reported short-term borrowings."
    debt_metrics: tuple[BalanceSheetMetric, ...] = (
        "short_term_borrowings",
        "long_term_debt_current",
        "long_term_debt_noncurrent",
    )
    years = {f.fiscal_year for f in facts if f.metric in debt_metrics and f.fiscal_year is not None}
    for key in debt_metrics:
        if key not in balances:
            issues[key] += " Debt coverage is incomplete."
        elif len(years) > 1:
            issues[key] = "Debt components have inconsistent fiscal years."
    return facts, issues


def _annual_amounts(
    concept: object, filing: FilingReference, unit: str = "USD"
) -> set[tuple[date, int, Decimal]]:
    if not isinstance(concept, dict):
        return set()
    units = concept.get("units")
    rows = units.get(unit) if isinstance(units, dict) else None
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
        except KeyError, TypeError, ValueError:
            continue
        value = Decimal(row["val"])
        # A full-year span both accommodates 52/53-week calendars and
        # excludes quarters ending on the annual reporting date.
        if 350 <= (filing.report_date - start).days <= 380 and value.is_finite():
            amounts.add((start, row["fy"], value))
    return amounts


def normalize_diluted_eps(
    payload: dict, filing: FilingReference
) -> tuple[FinancialFact | None, str | None]:
    """Keep per-share data separate from historical company totals."""
    if payload.get("cik") != int(filing.cik) or filing.form != "10-K":
        return None, "EPS issuer or filing mismatch."
    namespace = payload["facts"].get("us-gaap")
    tag = "EarningsPerShareDiluted"
    concept = namespace.get(tag) if isinstance(namespace, dict) else None
    amounts = _annual_amounts(concept, filing, "USD/shares")
    if not amounts:
        return None, "Missing annual diluted EPS in USD/shares."
    if len(amounts) != 1:
        return None, "Conflicting annual diluted EPS facts."
    ((start, year, value),) = amounts
    return FinancialFact(
        metric="diluted_eps",
        value=value,
        unit="USD/shares",
        period_start=start,
        period_end=filing.report_date,
        fiscal_year=year,
        fiscal_period="FY",
        evidence=Evidence(
            source="SEC EDGAR Company Facts",
            url=filing.url,
            accession_number=filing.accession_number,
            filed_on=filing.filed_on,
            locator=f"Form 10-K · Item 8 · us-gaap:{tag}",
        ),
    ), None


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
            issues.append(
                DataIssue(
                    component="financials",
                    metric=metric,
                    code="conflicting_facts" if amounts else "missing_fact",
                    message="Expected one distinct USD amount for the selected annual filing.",
                )
            )
            continue
        ((start, fiscal_year, value),) = amounts
        if metric == "capital_expenditure" and value < 0:
            issues.append(
                DataIssue(
                    component="financials",
                    metric=metric,
                    code="invalid_capex",
                    message="Expected a nonnegative amount paid for property, plant and equipment.",
                )
            )
            continue
        facts.append(
            FinancialFact(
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
            )
        )

    if len({(fact.period_start, fact.fiscal_year) for fact in facts}) > 1:
        issues.append(
            DataIssue(
                component="financials",
                code="conflicting_periods",
                message="Financial metrics disagree on the fiscal period of the selected filing.",
            )
        )
        # A cash flow discrepancy must not discard compatible income statement facts.
        income = [f for f in facts if f.metric in ("revenue", "net_income", "operating_income")]
        if len({(f.period_start, f.fiscal_year) for f in income}) > 1:
            facts = [f for f in facts if f not in income]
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
            issues = [
                DataIssue(
                    component="financials",
                    code="ambiguous_filing",
                    message="Multiple distinct original 10-K references for this reporting date.",
                )
            ]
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
                issues.append(
                    DataIssue(
                        component="financials",
                        code="nonconsecutive_periods",
                        message=f"Periods ending {end} and {newer_end} are not consecutive fiscal years.",
                    )
                )
        history[end] = facts, issues
        newer_end = end
    return history
