import json
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.models.schemas import CompanySnapshot, FinancialIndicator
from app.services.financial_calculator import calculate_profitability
from app.services.financial_facts import normalize_annual_facts
from app.tools.sec_edgar import FilingReference


@pytest.fixture
def snapshot():
    filing = FilingReference(
        cik="0000320193",
        form="10-K",
        accession_number="0000320193-24-000123",
        filed_on="2024-11-01",
        report_date="2024-09-28",
        url="https://www.sec.gov/Archives/edgar/data/320193/000032019324000123/aapl-20240928.htm",
    )
    path = Path(__file__).parent / "fixtures" / "sec-apple-company-facts.json"
    facts, issues = normalize_annual_facts(json.loads(path.read_bytes()), filing)
    assert not issues
    company = {"name": "Apple Inc.", "cik": filing.cik}
    return CompanySnapshot(
        gathered_at="2024-11-02T00:00:00Z",
        company=company,
        listing={**company, "ticker": "AAPL", "exchange": "Nasdaq"},
        financial_facts=facts,
    )


def test_apple_fy2024_without_price(snapshot):
    before = snapshot.model_copy(deep=True)
    assert snapshot.closing_price is None
    net, operating = calculate_profitability(snapshot)
    assert snapshot == before
    assert (net.metric, operating.metric) == ("net_profit_margin", "operating_margin")
    assert round(net.value, 2) == Decimal("23.97")
    assert round(operating.value, 2) == Decimal("31.51")
    facts = {f.metric: f for f in before.financial_facts}
    for result, name in [(net, "net_income"), (operating, "operating_income")]:
        assert result.status == "available" and result.reason is None
        assert result.unit == "%"
        assert result.period_start == date(2023, 10, 1)
        assert result.period_end == date(2024, 9, 28)
        assert result.formula == f"{name} / revenue * 100"
        assert result.inputs == [facts[name], facts["revenue"]]
        assert result.value == facts[name].value * 100 / facts["revenue"].value


@pytest.mark.parametrize("amount", ["-1.25", "0", "1.25"])
def test_signed_income(snapshot, amount):
    for fact in snapshot.financial_facts:
        fact.value = Decimal(8) if fact.metric == "revenue" else Decimal(amount)
    for result in calculate_profitability(snapshot):
        assert result.value == Decimal(amount) * Decimal("12.5")


def assert_unavailable(result):
    assert result.status == "unavailable"
    assert result.value is None and result.reason


@pytest.mark.parametrize("amount", ["0", "-1"])
def test_nonpositive_revenue(snapshot, amount):
    next(f for f in snapshot.financial_facts if f.metric == "revenue").value = Decimal(amount)
    for result in calculate_profitability(snapshot):
        assert_unavailable(result)


@pytest.mark.parametrize("metric", ["revenue", "net_income", "operating_income"])
@pytest.mark.parametrize("case", ["missing", "duplicate", "conflict"])
def test_requires_unique_inputs(snapshot, metric, case):
    original = calculate_profitability(snapshot)
    fact = next(f for f in snapshot.financial_facts if f.metric == metric)
    if case == "missing":
        snapshot.financial_facts.remove(fact)
    else:
        extra = fact.model_copy(deep=True)
        if case == "conflict":
            extra.value += 1
        snapshot.financial_facts.append(extra)

    for previous, result in zip(original, calculate_profitability(snapshot), strict=True):
        if fact in previous.inputs:
            assert_unavailable(result)
            assert result.inputs.count(fact) == {"missing": 0, "duplicate": 2, "conflict": 1}[case]
            if case == "conflict":
                assert extra in result.inputs
        else:
            assert result == previous


@pytest.mark.parametrize(
    "field, value",
    [
        ("period_start", date(2023, 10, 2)),
        ("period_end", date(2024, 9, 29)),
        ("fiscal_year", 2023),
        ("unit", "EUR"),
        ("accession_number", None),
        ("accession_number", "0000320193-24-000124"),
        ("filed_on", date(2024, 11, 2)),
        ("filed_on", None),
        ("url", "https://example.org/other.htm"),
    ],
)
def test_incompatible_net_income(snapshot, field, value):
    fact = next(f for f in snapshot.financial_facts if f.metric == "net_income")
    target = fact.evidence if field in {"accession_number", "filed_on", "url"} else fact
    setattr(target, field, value)
    net, operating = calculate_profitability(snapshot)
    assert_unavailable(net)
    if field in {"period_start", "period_end"}:
        assert net.period_start is net.period_end is None
    assert operating.status == "available"


@pytest.mark.parametrize("value", ["Infinity", "NaN", None])
def test_available_requires_finite_value(snapshot, value):
    data = calculate_profitability(snapshot)[0].model_dump()
    with pytest.raises(ValidationError):
        FinancialIndicator(**{**data, "value": value})
