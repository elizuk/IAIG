"""Synthetic annual filings and Company Facts for a calendar-year issuer."""

from datetime import date

import pytest

from app.services.financial_facts import (
    normalize_annual_facts,
    normalize_historical_facts,
    select_annual_filings,
)
from app.tools.sec_edgar import FilingReference


def annual(year):
    return FilingReference(
        cik="0000000001", form="10-K", accession_number=f"0000000001-{year % 100}-000001",
        report_date=date(year, 12, 31), filed_on=date(year + 1, 2, 1),
        url=f"https://example.org/{year}.htm",
    )


LATEST = annual(2024)
PRIOR = annual(2023)
OLDEST = annual(2022)
FILINGS = [LATEST, PRIOR, OLDEST]


def company_facts():
    concepts = {}
    for tag, amount in [("Revenues", 500), ("NetIncomeLoss", 20), ("OperatingIncomeLoss", 30)]:
        rows = []
        for filing in FILINGS:
            year = filing.report_date.year
            rows.append(dict(
                start=f"{year}-01-01", end=str(filing.report_date), fy=year,
                fp="FY", form="10-K", accn=filing.accession_number,
                filed=str(filing.filed_on), val=amount + year - 2022,
            ))
        concepts[tag] = {"units": {"USD": rows}}
    return {"facts": {"us-gaap": concepts}}


def test_selection_preserves_anchor_filters_and_limits_periods():
    # The SEC parser already excludes amendments. Simulate an unvalidated extra form.
    candidates = [
        annual(2021), annual(2025), OLDEST, PRIOR, PRIOR.model_copy(),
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
        assert len(history[OLDEST.report_date][0]) == 3


def test_history_matches_single_period_and_preserves_original_evidence():
    payload = company_facts()
    history = normalize_historical_facts(payload, LATEST, FILINGS[::-1])
    for filing in FILINGS:
        end = filing.report_date
        facts, issues = history[end]
        assert (facts, issues) == normalize_annual_facts(payload, filing)
        assert not issues
        assert [f.metric for f in facts] == ["revenue", "net_income", "operating_income"]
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
    assert len(facts) == 3
    assert [i.code for i in issues] == ["nonconsecutive_periods"]


def test_comparatives_and_amendments_cannot_fill_gaps_or_override_originals():
    payload = company_facts()
    concepts = payload["facts"]["us-gaap"]
    for tag in ["Revenues", "NetIncomeLoss"]:
        rows = concepts[tag]["units"]["USD"]
        original = rows[1]
        if tag == "NetIncomeLoss":
            rows.remove(original)
        rows.append(dict(original, accn=LATEST.accession_number, filed=str(LATEST.filed_on), val=999))
        rows.append(dict(original, form="10-K/A", val=888))
    operating = concepts["OperatingIncomeLoss"]["units"]["USD"]
    operating.append(dict(operating[2], val=777))

    history = normalize_historical_facts(payload, LATEST, FILINGS)
    assert history[LATEST.report_date][1] == []
    facts, issues = history[PRIOR.report_date]
    assert [(f.metric, f.value) for f in facts] == [("revenue", 501), ("operating_income", 31)]
    assert [(i.metric, i.code) for i in issues] == [("net_income", "missing_fact")]
    facts, issues = history[OLDEST.report_date]
    assert [f.metric for f in facts] == ["revenue", "net_income"]
    assert [(i.metric, i.code) for i in issues] == [("operating_income", "conflicting_facts")]


@pytest.mark.parametrize("change", [{"fy": 2025}, {"start": "2023-12-31"}])
def test_adjacent_report_dates_alone_do_not_establish_continuity(change):
    payload = company_facts()
    for concept in payload["facts"]["us-gaap"].values():
        concept["units"]["USD"][0].update(change)
    history = normalize_historical_facts(payload, LATEST, FILINGS)
    assert [i.code for i in history[PRIOR.report_date][1]] == ["nonconsecutive_periods"]
    assert history[OLDEST.report_date][1] == []
