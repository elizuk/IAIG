import json
from copy import deepcopy
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.models.schemas import BalanceSheetFact
from app.services.financial_calculator import calculate_cash_flow, calculate_financial_health
from app.services.financial_facts import normalize_annual_facts, normalize_balance_sheet_facts
from app.tools.sec_edgar import FilingReference

FILING = FilingReference(
    cik="0000320193",
    form="10-K",
    accession_number="0000320193-24-000123",
    filed_on="2024-11-01",
    report_date="2024-09-28",
    url="https://www.sec.gov/Archives/edgar/data/320193/000032019324000123/aapl-20240928.htm",
)


def apple_payload():
    path = Path(__file__).parent / "fixtures" / "sec-apple-company-facts.json"
    return json.loads(path.read_bytes())


def test_invalid_periods_and_units_are_not_substituted():
    payload = apple_payload()
    gaap = payload["facts"]["us-gaap"]
    net_income = gaap["NetIncomeLoss"]["units"]
    net_income["EUR"] = net_income.pop("USD")
    operating = gaap["OperatingIncomeLoss"]["units"]["USD"]
    operating[0]["start"] = "2024-06-30"  # A quarter ending on the last day of the fiscal year.
    facts, issues = normalize_annual_facts(payload, FILING)
    assert [fact.metric for fact in facts] == [
        "revenue",
        "operating_cash_flow",
        "capital_expenditure",
    ]
    assert {(issue.metric, issue.code) for issue in issues} == {
        ("net_income", "missing_fact"),
        ("operating_income", "missing_fact"),
    }


def test_same_filing_identical_duplicates_collapse_but_conflicts_are_withheld():
    payload = apple_payload()
    gaap = payload["facts"]["us-gaap"]
    net_income = gaap["NetIncomeLoss"]["units"]["USD"]
    operating = gaap["OperatingIncomeLoss"]["units"]["USD"]
    net_income.append(dict(net_income[0]))
    operating.append(dict(operating[0], val=operating[0]["val"] + 1))
    for concept in gaap.values():
        concept["units"]["USD"].reverse()
    facts, issues = normalize_annual_facts(payload, FILING)
    assert [fact.metric for fact in facts] == [
        "revenue",
        "net_income",
        "operating_cash_flow",
        "capital_expenditure",
    ]
    assert issues[0].metric == "operating_income"
    assert issues[0].code == "conflicting_facts"


@pytest.fixture
def balance_sheet():
    path = Path(__file__).parent / "fixtures" / "sec-apple-balance-sheet.json"
    return json.loads(path.read_bytes())


def test_apple_balances_match_item_8(balance_sheet):
    # Independently transcribed from the 2024 consolidated balance sheet, in millions.
    expected = {
        "total_assets": ("Assets", 364980),
        "current_assets": ("AssetsCurrent", 152987),
        "total_liabilities": ("Liabilities", 308030),
        "current_liabilities": ("LiabilitiesCurrent", 176392),
        "shareholders_equity": ("StockholdersEquity", 56950),
        "cash_and_cash_equivalents": ("CashAndCashEquivalentsAtCarryingValue", 29943),
        "commercial_paper": ("CommercialPaper", 9967),
        "long_term_debt_current": ("LongTermDebtCurrent", 10912),
        "long_term_debt_noncurrent": ("LongTermDebtNoncurrent", 85750),
    }
    facts, issues = normalize_balance_sheet_facts(balance_sheet, FILING)
    assert list(issues) == ["short_term_borrowings"]
    assert "incomplete" in issues["short_term_borrowings"]
    assert [f.metric for f in facts] == list(expected)
    for fact in facts:
        tag, millions = expected[fact.metric]
        assert isinstance(fact.value, Decimal) and fact.value == millions * 1_000_000
        assert fact.report_date == FILING.report_date
        assert fact.fiscal_year == 2024 and fact.unit == "USD"
        assert fact.evidence.url == FILING.url
        assert fact.evidence.accession_number == FILING.accession_number
        assert fact.evidence.filed_on == FILING.filed_on
        assert fact.evidence.locator == f"Form 10-K · Item 8 · us-gaap:{tag}"


def test_ineligible_rows_and_duplicates_do_not_change_balances(balance_sheet):
    expected = normalize_balance_sheet_facts(balance_sheet, FILING)
    rows = balance_sheet["facts"]["us-gaap"]["Assets"]["units"]["USD"]
    original = rows[0]
    rows.append(original.copy())
    for change in [
        {"start": "2023-10-01"},
        {"form": "10-Q"},
        {"fp": "Q4"},
        {"form": "10-K/A"},
        {"end": "2023-09-30"},
        {"filed": "2024-11-02"},
        {"accn": "other"},
        {"accn": "later", "filed": "2025-11-01", "fy": 2025},
    ]:
        rows.append(dict(original, val=42, **change))
    assert normalize_balance_sheet_facts(balance_sheet, FILING) == expected
    with pytest.raises(ValueError):
        normalize_balance_sheet_facts(balance_sheet, FILING.model_copy(update={"form": "10-Q"}))


def test_partial_balance_sheet_and_unknown_year(balance_sheet):
    concepts = balance_sheet["facts"]["us-gaap"]
    del concepts["LongTermDebtCurrent"]
    units = concepts["Assets"]["units"]
    units["EUR"] = units.pop("USD")
    rows = concepts["Liabilities"]["units"]["USD"]
    rows.append(dict(rows[0], val=123))
    equity = concepts["StockholdersEquity"]["units"]["USD"][0]
    equity["val"] = -123
    del equity["fy"]
    facts, issues = normalize_balance_sheet_facts(balance_sheet, FILING)
    by_name = {f.metric: f for f in facts}
    assert set(issues) == {
        "total_assets",
        "total_liabilities",
        "short_term_borrowings",
        "long_term_debt_current",
    }
    assert not by_name.keys() & issues.keys()
    assert "Conflicting" in issues["total_liabilities"]
    assert by_name["shareholders_equity"].value == -123
    assert by_name["shareholders_equity"].fiscal_year is None
    assert by_name["long_term_debt_noncurrent"].value == 85750000000


@pytest.mark.parametrize(
    "tag, metric",
    [
        ("Assets", "total_assets"),
        ("AssetsCurrent", "current_assets"),
        ("Liabilities", "total_liabilities"),
        ("LiabilitiesCurrent", "current_liabilities"),
        ("CashAndCashEquivalentsAtCarryingValue", "cash_and_cash_equivalents"),
        ("CommercialPaper", "commercial_paper"),
        ("LongTermDebtCurrent", "long_term_debt_current"),
        ("LongTermDebtNoncurrent", "long_term_debt_noncurrent"),
    ],
)
def test_negative_balance_withheld(balance_sheet, tag, metric):
    balance_sheet["facts"]["us-gaap"][tag]["units"]["USD"][0]["val"] = -1
    facts, issues = normalize_balance_sheet_facts(balance_sheet, FILING)
    assert "negative" in issues[metric]
    assert metric not in {f.metric for f in facts}


def test_synthetic_short_term_aggregate_and_lease_exclusions(balance_sheet):
    concepts = balance_sheet["facts"]["us-gaap"]
    paper = concepts["CommercialPaper"]["units"]["USD"][0]
    short = dict(paper, val=12000000000)
    concepts["ShortTermBorrowings"] = {"units": {"USD": [short]}}
    for tag in (
        "OperatingLeaseLiabilityCurrent",
        "FinanceLeaseLiability",
        "LongTermDebtAndFinanceLeaseObligationsCurrent",
    ):
        concepts[tag] = {"units": {"USD": [dict(paper, val=123)]}}
    facts, issues = normalize_balance_sheet_facts(balance_sheet, FILING)
    assert not issues and len(facts) == 10
    assert next(f.value for f in facts if f.metric == "short_term_borrowings") == short["val"]
    short["val"] = 0
    facts, issues = normalize_balance_sheet_facts(balance_sheet, FILING)
    assert "exceeds" in issues["short_term_borrowings"]
    assert next(f.value for f in facts if f.metric == "short_term_borrowings") == 0
    short["val"] = -1
    facts, issues = normalize_balance_sheet_facts(balance_sheet, FILING)
    assert "negative" in issues["short_term_borrowings"]


@pytest.mark.parametrize("value", ["NaN", "Infinity", "-1"])
def test_balance_model_rejects_invalid_assets(balance_sheet, value):
    facts, _ = normalize_balance_sheet_facts(balance_sheet, FILING)
    with pytest.raises(ValidationError):
        BalanceSheetFact(**{**facts[0].model_dump(), "value": value})


def test_duration_and_instant_facts_remain_separate(balance_sheet):
    payload = apple_payload()
    annual = normalize_annual_facts(payload, FILING)
    balances = normalize_balance_sheet_facts(balance_sheet, FILING)
    payload["facts"]["us-gaap"].update(balance_sheet["facts"]["us-gaap"])
    assert normalize_annual_facts(payload, FILING) == annual
    assert normalize_balance_sheet_facts(payload, FILING) == balances


def test_incompatible_debt_years_retain_source_facts(balance_sheet):
    concepts = balance_sheet["facts"]["us-gaap"]
    concepts["LongTermDebtCurrent"]["units"]["USD"][0]["fy"] = 2023
    facts, issues = normalize_balance_sheet_facts(balance_sheet, FILING)
    assert "inconsistent" in issues["long_term_debt_current"]
    assert "inconsistent" in issues["long_term_debt_noncurrent"]
    assert {f.fiscal_year for f in facts if f.metric.startswith("long_term_debt")} == {2023, 2024}


@pytest.fixture
def complete_balances(balance_sheet):
    """Synthetic complete-debt amounts using the recorded filing's metadata."""
    concepts = balance_sheet["facts"]["us-gaap"]
    concepts["ShortTermBorrowings"] = deepcopy(concepts["CommercialPaper"])
    for tag, amount in {
        "ShortTermBorrowings": 20,
        "CommercialPaper": 10,
        "LongTermDebtCurrent": 30,
        "LongTermDebtNoncurrent": 50,
        "CashAndCashEquivalentsAtCarryingValue": 125,
        "StockholdersEquity": 80,
        "AssetsCurrent": 150,
        "LiabilitiesCurrent": 100,
    }.items():
        concepts[tag]["units"]["USD"][0]["val"] = amount
    facts, issues = normalize_balance_sheet_facts(balance_sheet, FILING)
    assert not issues
    return facts, issues


def test_apple_incomplete_debt_still_supports_liquidity(balance_sheet):
    balances = normalize_balance_sheet_facts(balance_sheet, FILING)
    results = calculate_financial_health(*balances)
    for result in results[:3]:
        assert result.status == "unavailable" and result.value is None
        assert result.reason == balances[1]["short_term_borrowings"]
        assert result.period_end == FILING.report_date
    assert results[3].value == Decimal(152987) / 176392


def test_health_values_sources_and_no_double_counting(complete_balances):
    before = deepcopy(complete_balances)
    results = calculate_financial_health(*complete_balances)
    assert complete_balances == before
    assert [r.metric for r in results] == [
        "total_debt",
        "net_debt",
        "debt_to_equity",
        "current_ratio",
    ]
    assert [r.value for r in results] == [100, -25, Decimal("1.25"), Decimal("1.5")]
    assert [r.unit for r in results] == ["USD", "USD", "ratio", "ratio"]
    by_name = {f.metric: f for f in before[0]}
    debt = ["short_term_borrowings", "long_term_debt_current", "long_term_debt_noncurrent"]
    assert results[0].formula == " + ".join(debt)
    for result, names in zip(
        results,
        [
            debt,
            debt + ["cash_and_cash_equivalents"],
            debt + ["shareholders_equity"],
            ["current_assets", "current_liabilities"],
        ],
        strict=True,
    ):
        assert result.inputs == [by_name[name] for name in names]
        assert result.status == "available" and result.reason is None
        assert result.period_end == FILING.report_date and result.period_start is None
        assert result.formula


@pytest.mark.parametrize(
    "metric, amount, expected",
    [
        ("shareholders_equity", 50, [100, -25, 2, Decimal("1.5")]),
        ("shareholders_equity", 0, [100, -25, None, Decimal("1.5")]),
        ("shareholders_equity", -50, [100, -25, None, Decimal("1.5")]),
        ("current_liabilities", 0, [100, -25, Decimal("1.25"), None]),
        ("cash_and_cash_equivalents", None, [100, None, Decimal("1.25"), Decimal("1.5")]),
    ],
)
def test_health_for_selected_reporting_date(complete_balances, metric, amount, expected):
    facts, issues = complete_balances
    target = next(f for f in facts if f.metric == metric)
    if amount is None:
        facts.remove(target)
    else:
        target.value = Decimal(amount)
    results = calculate_financial_health(facts, issues, report_date=FILING.report_date)
    assert [r.value for r in results] == expected
    for result in results:
        assert result.period_end == FILING.report_date
        assert all(f.evidence.url == FILING.url for f in result.inputs)
        if result.value is None:
            assert result.reason


def test_consistent_balances_from_wrong_year_are_rejected(complete_balances):
    end = date(2025, 9, 27)
    results = calculate_financial_health(*complete_balances, report_date=end)
    for result in results:
        assert result.value is None and result.reason
        assert result.period_end == end
        assert all(f.report_date == FILING.report_date for f in result.inputs)


def test_explicit_zero_debt(complete_balances):
    for fact in complete_balances[0]:
        if fact.metric in (
            "short_term_borrowings",
            "commercial_paper",
            "long_term_debt_current",
            "long_term_debt_noncurrent",
        ):
            fact.value = Decimal(0)
    assert [r.value for r in calculate_financial_health(*complete_balances)][:3] == [0, -125, 0]


@pytest.mark.parametrize(
    "name, amount, index",
    [
        ("shareholders_equity", 0, 2),
        ("shareholders_equity", -1, 2),
        ("current_liabilities", 0, 3),
    ],
)
def test_nonpositive_denominator_only_blocks_its_ratio(complete_balances, name, amount, index):
    next(f for f in complete_balances[0] if f.metric == name).value = Decimal(amount)
    results = calculate_financial_health(*complete_balances)
    assert [i for i, r in enumerate(results) if r.value is None] == [index]
    assert "positive" in results[index].reason


def test_negative_liabilities_are_withheld_before_calculation(balance_sheet):
    balance_sheet["facts"]["us-gaap"]["LiabilitiesCurrent"]["units"]["USD"][0]["val"] = -1
    balances = normalize_balance_sheet_facts(balance_sheet, FILING)
    ratio = calculate_financial_health(*balances)[-1]
    assert ratio.value is None and "negative" in ratio.reason
    assert ratio.inputs == [f for f in balances[0] if f.metric == "current_assets"]


@pytest.mark.parametrize("problem", ["missing", "conflict", "duplicate", "limitation"])
def test_debt_requires_unambiguous_components(complete_balances, problem):
    facts, issues = complete_balances
    fact = next(f for f in facts if f.metric == "long_term_debt_current")
    if problem == "missing":
        facts.remove(fact)
    elif problem == "limitation":
        issues["short_term_borrowings"] = "Commercial paper exceeds short-term borrowings."
    else:
        extra = fact.model_copy(deep=True)
        if problem == "conflict":
            extra.value += 1
        facts.append(extra)
    results = calculate_financial_health(facts, issues)
    assert all(r.value is None and r.reason for r in results[:3])
    assert results[-1].value == Decimal("1.5")


@pytest.mark.parametrize(
    "field, value",
    [
        ("report_date", date(2023, 9, 30)),
        ("fiscal_year", 2023),
        ("fiscal_year", None),
        ("unit", "EUR"),
        ("filed_on", date(2024, 11, 2)),
        ("accession_number", None),
        ("accession_number", "another"),
        ("url", "https://example.org/other.htm"),
    ],
)
def test_incompatible_cash_only_blocks_net_debt(complete_balances, field, value):
    cash = next(f for f in complete_balances[0] if f.metric == "cash_and_cash_equivalents")
    target = cash.evidence if field in {"filed_on", "accession_number", "url"} else cash
    setattr(target, field, value)
    results = calculate_financial_health(*complete_balances)
    assert [i for i, r in enumerate(results) if r.value is None] == [1]
    assert results[1].reason
    if field == "report_date":
        assert results[1].period_end is None


def test_apple_cash_flow_from_original_annual_disclosures():
    facts, issues = normalize_annual_facts(apple_payload(), FILING)
    assert not issues
    before = deepcopy(facts)
    fcf, margin = calculate_cash_flow(facts, FILING.report_date)
    assert facts == before
    assert (fcf.metric, fcf.value, fcf.unit) == ("free_cash_flow", 108807000000, "USD")
    assert margin.metric == "free_cash_flow_margin" and margin.unit == "%"
    assert margin.value == Decimal(108807) * 100 / 391035
    assert fcf.inputs == before[3:]
    assert margin.inputs == before[3:] + [before[0]]
    for result in (fcf, margin):
        assert result.period_start == date(2023, 10, 1)
        assert result.period_end == FILING.report_date
        assert result.status == "available" and result.formula
    for fact, tag in zip(
        fcf.inputs,
        [
            "NetCashProvidedByUsedInOperatingActivities",
            "PaymentsToAcquirePropertyPlantAndEquipment",
        ],
        strict=True,
    ):
        assert fact.evidence.locator.endswith("us-gaap:" + tag)
        assert fact.evidence.accession_number == FILING.accession_number
        assert fact.evidence.url == FILING.url


@pytest.mark.parametrize(
    "operating, capex, expected", [(-5, 2, -7), (1, 2, -1), (0, 0, 0), (5, 0, 5)]
)
def test_cash_flow_signs(operating, capex, expected):
    payload = apple_payload()
    gaap = payload["facts"]["us-gaap"]
    gaap["NetCashProvidedByUsedInOperatingActivities"]["units"]["USD"][0]["val"] = operating
    gaap["PaymentsToAcquirePropertyPlantAndEquipment"]["units"]["USD"][0]["val"] = capex
    facts, issues = normalize_annual_facts(payload, FILING)
    assert not issues
    fcf, margin = calculate_cash_flow(facts, FILING.report_date)
    assert fcf.value == expected
    assert margin.value == Decimal(expected) * 100 / 391035000000


@pytest.mark.parametrize(
    "problem, code",
    [
        ("missing", "missing_fact"),
        ("quarter", "missing_fact"),
        ("negative", "invalid_capex"),
        ("conflict", "conflicting_facts"),
        ("period", "conflicting_periods"),
    ],
)
def test_bad_capex_preserves_other_facts(problem, code):
    payload = apple_payload()
    gaap = payload["facts"]["us-gaap"]
    rows = gaap["PaymentsToAcquirePropertyPlantAndEquipment"]["units"]["USD"]
    gaap["PaymentsToAcquireProductiveAssets"] = {"units": {"USD": [dict(rows[0], val=999)]}}
    if problem == "missing":
        rows.pop(0)  # Only later comparative disclosures remain.
    elif problem == "quarter":
        rows[0]["start"] = "2024-07-01"
    elif problem == "negative":
        rows[0]["val"] = -12
    elif problem == "conflict":
        rows.append(dict(rows[0], val=23))
    else:
        rows[0]["start"] = "2023-10-02"
    facts, issues = normalize_annual_facts(payload, FILING)
    assert [i.code for i in issues] == [code]
    assert [f.metric for f in facts[:4]] == [
        "revenue",
        "net_income",
        "operating_income",
        "operating_cash_flow",
    ]
    assert all(r.value is None and r.reason for r in calculate_cash_flow(facts, FILING.report_date))


@pytest.mark.parametrize(
    "problem", ["missing", "zero", "negative", "period", "duplicate", "filing"]
)
def test_bad_revenue_only_blocks_fcf_margin(problem):
    facts, _ = normalize_annual_facts(apple_payload(), FILING)
    revenue = facts[0]
    if problem == "missing":
        facts.remove(revenue)
    elif problem in ("zero", "negative"):
        revenue.value = Decimal(0 if problem == "zero" else -1)
    elif problem == "period":
        revenue.fiscal_year -= 1
    elif problem == "duplicate":
        facts.append(revenue)
    else:
        revenue.evidence.accession_number = "other"
    fcf, margin = calculate_cash_flow(facts, FILING.report_date)
    assert fcf.value == 108807000000
    assert margin.value is None and margin.reason


@pytest.mark.parametrize("problem", ["missing", "duplicate", "filing", "unit"])
def test_incompatible_operating_cash_flow(problem):
    facts, _ = normalize_annual_facts(apple_payload(), FILING)
    operating = next(f for f in facts if f.metric == "operating_cash_flow")
    if problem == "missing":
        facts.remove(operating)
    elif problem == "duplicate":
        facts.append(operating)
    elif problem == "filing":
        operating.evidence.filed_on = date(2025, 1, 1)
    else:
        operating.unit = "EUR"
    assert all(r.value is None and r.reason for r in calculate_cash_flow(facts, FILING.report_date))


def test_zero_paper_and_overlapping_current_debt_do_not_establish_short_borrowings(balance_sheet):
    concepts = balance_sheet["facts"]["us-gaap"]
    concepts["CommercialPaper"]["units"]["USD"][0]["val"] = 0
    concepts["DebtCurrent"] = deepcopy(concepts["LongTermDebtCurrent"])
    balances = normalize_balance_sheet_facts(balance_sheet, FILING)
    assert "short_term_borrowings" in balances[1]
    assert calculate_financial_health(*balances)[0].value is None
    concepts["ShortTermBorrowings"] = deepcopy(concepts["CommercialPaper"])
    balances = normalize_balance_sheet_facts(balance_sheet, FILING)
    assert not balances[1]
    assert calculate_financial_health(*balances)[0].value == (10912 + 85750) * 1_000_000
