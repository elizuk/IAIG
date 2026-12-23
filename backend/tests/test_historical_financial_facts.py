"""Synthetic annual filings and Company Facts for a calendar-year issuer."""

from copy import deepcopy
from datetime import date
from decimal import Decimal

import pytest

from app.models.schemas import DataIssue
from app.services.financial_calculator import calculate_cash_flow, calculate_historical_performance
from app.services.financial_facts import (
    normalize_annual_facts,
    normalize_historical_facts,
    select_annual_filings,
)
from app.tools.sec_edgar import FilingReference


def annual(year):
    return FilingReference(
        cik="0000000001",
        form="10-K",
        accession_number=f"0000000001-{year % 100}-000001",
        report_date=date(year, 12, 31),
        filed_on=date(year + 1, 2, 1),
        url=f"https://example.org/{year}.htm",
    )


LATEST = annual(2024)
PRIOR = annual(2023)
OLDEST = annual(2022)
FILINGS = [LATEST, PRIOR, OLDEST]


def company_facts():
    concepts = {}
    for tag, amount in [
        ("Revenues", 500),
        ("NetIncomeLoss", 20),
        ("OperatingIncomeLoss", 30),
        ("NetCashProvidedByUsedInOperatingActivities", 80),
        ("PaymentsToAcquirePropertyPlantAndEquipment", 15),
    ]:
        rows = []
        for filing in FILINGS:
            year = filing.report_date.year
            rows.append(
                dict(
                    start=f"{year}-01-01",
                    end=str(filing.report_date),
                    fy=year,
                    fp="FY",
                    form="10-K",
                    accn=filing.accession_number,
                    filed=str(filing.filed_on),
                    val=amount + year - 2022,
                )
            )
        concepts[tag] = {"units": {"USD": rows}}
    return {"facts": {"us-gaap": concepts}}


def test_selection_preserves_anchor_filters_and_limits_periods():
    # The SEC parser already excludes amendments. Simulate an unvalidated extra form.
    candidates = [
        annual(2021),
        annual(2025),
        OLDEST,
        PRIOR,
        PRIOR.model_copy(),
        PRIOR.model_copy(update={"form": "10-Q"}),
        PRIOR.model_copy(update={"form": "10-K/A"}),
        PRIOR.model_copy(update={"cik": "0000000002"}),
    ]
    for order in [candidates, candidates[::-1]]:
        assert list(select_annual_filings(LATEST, order).values()) == FILINGS
    assert list(select_annual_filings(LATEST, []).values()) == [LATEST]
    with pytest.raises(ValueError):
        select_annual_filings(LATEST.model_copy(update={"form": "10-Q"}), FILINGS)


@pytest.mark.parametrize("disputed", [LATEST, PRIOR])
def test_ambiguous_period_is_visible_and_never_replaced(disputed):
    other = disputed.model_copy(update={"accession_number": "0000000001-24-000099"})
    candidates = [other, *FILINGS, annual(2021), disputed]
    for order in [candidates, candidates[::-1]]:
        history = normalize_historical_facts(company_facts(), LATEST, order)
        assert list(history) == [f.report_date for f in FILINGS]
        facts, issues = history[disputed.report_date]
        assert not facts
        assert [issue.code for issue in issues] == ["ambiguous_filing"]
        assert len(history[OLDEST.report_date][0]) == 5


def test_history_matches_single_period_and_preserves_original_evidence():
    payload = company_facts()
    history = normalize_historical_facts(payload, LATEST, FILINGS[::-1])
    for filing in FILINGS:
        end = filing.report_date
        facts, issues = history[end]
        assert (facts, issues) == normalize_annual_facts(payload, filing)
        assert not issues
        assert [f.metric for f in facts] == [
            "revenue",
            "net_income",
            "operating_income",
            "operating_cash_flow",
            "capital_expenditure",
        ]
        fcf, margin = calculate_cash_flow(facts, end)
        assert fcf.value == 65
        assert margin.value == Decimal(6500) / facts[0].value
        assert all(f.evidence.accession_number == filing.accession_number for f in margin.inputs)
        assert facts[0].value == 500 + end.year - 2022
        for fact in facts:
            assert fact.unit == "USD" and fact.fiscal_period == "FY"
            assert fact.fiscal_year == end.year
            assert fact.period_start == date(end.year, 1, 1) and fact.period_end == end
            assert fact.evidence.accession_number == filing.accession_number
            assert fact.evidence.filed_on == filing.filed_on
            assert fact.evidence.url == filing.url
            assert "Item 8" in fact.evidence.locator


def test_missing_year_keeps_older_period_and_flags_gap():
    history = normalize_historical_facts(company_facts(), LATEST, [OLDEST])
    assert list(history) == [LATEST.report_date, OLDEST.report_date]
    facts, issues = history[OLDEST.report_date]
    assert len(facts) == 5
    assert [i.code for i in issues] == ["nonconsecutive_periods"]


def test_comparatives_and_amendments_cannot_fill_gaps_or_override_originals():
    payload = company_facts()
    concepts = payload["facts"]["us-gaap"]
    for tag in ["Revenues", "NetIncomeLoss"]:
        rows = concepts[tag]["units"]["USD"]
        original = rows[1]
        if tag == "NetIncomeLoss":
            rows.remove(original)
        rows.append(
            dict(original, accn=LATEST.accession_number, filed=str(LATEST.filed_on), val=999)
        )
        rows.append(dict(original, form="10-K/A", val=888))
    operating = concepts["OperatingIncomeLoss"]["units"]["USD"]
    operating.append(dict(operating[2], val=777))

    history = normalize_historical_facts(payload, LATEST, FILINGS)
    assert history[LATEST.report_date][1] == []
    facts, issues = history[PRIOR.report_date]
    assert [(f.metric, f.value) for f in facts] == [
        ("revenue", 501),
        ("operating_income", 31),
        ("operating_cash_flow", 81),
        ("capital_expenditure", 16),
    ]
    assert [(i.metric, i.code) for i in issues] == [("net_income", "missing_fact")]
    facts, issues = history[OLDEST.report_date]
    assert [f.metric for f in facts] == [
        "revenue",
        "net_income",
        "operating_cash_flow",
        "capital_expenditure",
    ]
    assert [(i.metric, i.code) for i in issues] == [("operating_income", "conflicting_facts")]


@pytest.mark.parametrize("change", [{"fy": 2025}, {"start": "2023-12-31"}])
def test_adjacent_report_dates_alone_do_not_establish_continuity(change):
    payload = company_facts()
    for concept in payload["facts"]["us-gaap"].values():
        concept["units"]["USD"][0].update(change)
    history = normalize_historical_facts(payload, LATEST, FILINGS)
    assert [i.code for i in history[PRIOR.report_date][1]] == ["nonconsecutive_periods"]
    assert history[OLDEST.report_date][1] == []


@pytest.fixture
def history():
    payload = company_facts()
    for tag, amounts in [
        ("Revenues", [120, 100, 200]),
        ("NetIncomeLoss", [12, -10, 0]),
        ("OperatingIncomeLoss", [-6, 20, -40]),
    ]:
        rows = payload["facts"]["us-gaap"][tag]["units"]["USD"]
        for row, value in zip(rows, amounts, strict=True):
            row["val"] = value
    return normalize_historical_facts(payload, LATEST, FILINGS)


def test_three_year_performance_in_reporting_order(history):
    before = deepcopy(history)
    results = calculate_historical_performance(history)
    assert history == before
    assert calculate_historical_performance(dict(reversed(history.items()))) == results
    margins = ["net_profit_margin", "operating_margin"]
    changes = ["revenue_growth_yoy", "net_income_change", "operating_income_change"]
    assert [r.metric for r in results] == (margins + changes) * 2 + margins
    assert [r.value for r in results] == [10, -5, 20, 22, -26, -10, 20, -50, -10, 60, 0, -20]
    assert [r.unit for r in results] == ["%", "%", "%", "USD", "USD"] * 2 + ["%", "%"]
    for index, result in enumerate(results):
        filing = FILINGS[index // 5]
        assert result.status == "available" and result.reason is None
        assert result.period_end == filing.report_date
        assert result.period_start == date(filing.report_date.year, 1, 1)
        if result.metric in margins:
            assert result.comparison_period_start is result.comparison_period_end is None
            assert all(f.period_end == result.period_end for f in result.inputs)
        else:
            previous = FILINGS[index // 5 + 1]
            assert result.comparison_period_start == date(previous.report_date.year, 1, 1)
            assert result.comparison_period_end == previous.report_date
            for fact, source in zip(result.inputs, [filing, previous], strict=True):
                assert fact.evidence.accession_number == source.accession_number
                assert fact.evidence.filed_on == source.filed_on
                assert fact.evidence.url == source.url
    assert results[2].formula == "(current_revenue - previous_revenue) / previous_revenue * 100"
    assert results[3].formula == "current_net_income - previous_net_income"


def assert_unavailable(results):
    assert results
    assert all(r.status == "unavailable" and r.value is None and r.reason for r in results)


@pytest.mark.parametrize(
    "current, previous, expected",
    [
        (100, 0, None),
        (100, -1, None),
        (-1, 100, None),
        (0, 100, -100),
        (4, 3, Decimal(100) / 3),
    ],
)
def test_growth_bases_do_not_affect_income_changes(history, current, previous, expected):
    history[LATEST.report_date][0][0].value = Decimal(current)
    history[PRIOR.report_date][0][0].value = Decimal(previous)
    results = calculate_historical_performance(history)
    if expected is None:
        assert_unavailable([results[2]])
    else:
        assert results[2].value == expected
    assert [r.value for r in results[3:5]] == [22, -26]


@pytest.mark.parametrize("problem", ["missing", "duplicate", "conflict", "unit", "filing"])
def test_net_income_problem_is_local_to_dependent_results(history, problem):
    facts, _ = history[PRIOR.report_date]
    net = facts[1]
    if problem == "missing":
        facts.remove(net)
    elif problem == "unit":
        net.unit = "EUR"
    elif problem == "filing":
        net.evidence.accession_number = None
    else:
        extra = net.model_copy(deep=True)
        if problem == "conflict":
            extra.value += 1
        facts.append(extra)
    results = calculate_historical_performance(history)
    assert_unavailable([results[i] for i in (3, 5, 8)])
    assert [i for i, r in enumerate(results) if r.status == "unavailable"] == [3, 5, 8]


@pytest.mark.parametrize(
    "field, value",
    [
        ("fiscal_year", 2025),
        ("period_start", date(2024, 1, 2)),
        ("period_end", date(2024, 12, 30)),
        ("period_start", date(2024, 10, 1)),
    ],
)
def test_comparison_checks_each_metrics_dates(history, field, value):
    setattr(history[LATEST.report_date][0][0], field, value)
    results = calculate_historical_performance(history)
    assert_unavailable([results[2]])
    assert results[3].value == 22


def test_gap_issue_only_blocks_pair_with_newer_year(history):
    history[PRIOR.report_date][1].append(
        DataIssue(component="financials", code="nonconsecutive_periods", message="Period gap.")
    )
    results = calculate_historical_performance(history)
    assert_unavailable(results[2:5])
    assert [r.value for r in results[5:10]] == [-10, 20, -50, -10, 60]


def test_missing_year_does_not_create_growth(history):
    del history[PRIOR.report_date]
    results = calculate_historical_performance(history)
    assert_unavailable(results[2:5])
    assert results[2].comparison_period_end == OLDEST.report_date
    assert [r.value for r in results[5:]] == [0, -20]
    del history[OLDEST.report_date]
    assert calculate_historical_performance(history) == results[:2]
    assert calculate_historical_performance({}) == []


def test_empty_middle_period_keeps_dates_and_blocks_both_comparisons(history):
    history[PRIOR.report_date][0].clear()
    results = calculate_historical_performance(history)
    assert_unavailable(results[2:10])
    assert results[2].comparison_period_end == results[5].period_end == PRIOR.report_date
    assert results[5].period_start is None
    assert results[0].value == 10 and results[-1].value == -20
