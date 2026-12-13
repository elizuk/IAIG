import json
from pathlib import Path

from app.services.financial_facts import normalize_annual_facts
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
