import json
from decimal import Decimal
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.models.schemas import BalanceSheetFact
from app.services.financial_facts import normalize_annual_facts, normalize_balance_sheet_facts
from app.tools.sec_edgar import FilingReference

FILING = FilingReference(
    cik="0000320193", form="10-K", accession_number="0000320193-24-000123",
    filed_on="2024-11-01", report_date="2024-09-28",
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
    assert [fact.metric for fact in facts] == ["revenue"]
    assert {(issue.metric, issue.code) for issue in issues} == {
        ("net_income", "missing_fact"), ("operating_income", "missing_fact"),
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
    assert [fact.metric for fact in facts] == ["revenue", "net_income"]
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
        {"start": "2023-10-01"}, {"form": "10-Q"}, {"fp": "Q4"}, {"form": "10-K/A"},
        {"end": "2023-09-30"}, {"filed": "2024-11-02"}, {"accn": "other"},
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
        "total_assets", "total_liabilities", "short_term_borrowings", "long_term_debt_current",
    }
    assert not by_name.keys() & issues.keys()
    assert "Conflicting" in issues["total_liabilities"]
    assert by_name["shareholders_equity"].value == -123
    assert by_name["shareholders_equity"].fiscal_year is None
    assert by_name["long_term_debt_noncurrent"].value == 85750000000


@pytest.mark.parametrize("tag, metric", [
    ("Assets", "total_assets"), ("AssetsCurrent", "current_assets"),
    ("Liabilities", "total_liabilities"), ("LiabilitiesCurrent", "current_liabilities"),
    ("CashAndCashEquivalentsAtCarryingValue", "cash_and_cash_equivalents"),
    ("CommercialPaper", "commercial_paper"), ("LongTermDebtCurrent", "long_term_debt_current"),
    ("LongTermDebtNoncurrent", "long_term_debt_noncurrent"),
])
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
    for tag in ("OperatingLeaseLiabilityCurrent", "FinanceLeaseLiability", "LongTermDebtAndFinanceLeaseObligationsCurrent"):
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
