"""Risk contracts and evidence checks without agent execution."""

import pytest
from pydantic import ValidationError

from app.agents.metric_prompt import resolve_aliases, risk_schema
from app.models.schemas import Evidence, RiskAnalysis, RiskFinding
from app.services.claim_verification import verify_risks
from app.services.financial_calculator import calculate_profitability
from tests.test_financial_calculator import snapshot as snapshot
from tests.test_market_calculator import calculate, prices as prices

PASSAGE = Evidence(source="SEC", url="https://example.com/filing", locator="Item 1A")
DOC = PASSAGE.evidence_id


@pytest.fixture
def metrics(snapshot, prices):
    _, margin = calculate_profitability(snapshot)
    high = calculate(prices)["drawdown_from_52w_high"]
    return {"margin": margin, "high": high}


def statement(*refs, ids=(), text="Margins are exposed to cost pressure.", kind="interpretation"):
    return dict(statement=text, kind=kind, metric_refs=list(refs), evidence_ids=list(ids))


def risk(interpretation, scenario=None, category="financial", assessment="HIGH"):
    return dict(
        category=category, assessment=assessment, interpretation=interpretation, scenario=scenario
    )


def test_contract_and_strict_schema():
    item = risk(statement("m01"))
    del item["scenario"]
    assert RiskAnalysis(risks=[item]).risks[0].scenario is None
    assert verify_risks({}, RiskAnalysis(risks=[])) == ([], [], [])
    schema = risk_schema(["m01", "m02"]).model_json_schema()
    assert list(schema["properties"]) == ["risks"]
    assert schema["properties"]["risks"]["maxItems"] == 5
    for model in [schema, *schema["$defs"].values()]:
        assert model["additionalProperties"] is False
        assert set(model["required"]) == set(model["properties"])
    for name in ("RiskInterpretation", "RiskScenario"):
        refs = schema["$defs"][name]["properties"]["metric_refs"]
        assert refs["items"]["enum"] == ["m01", "m02"]


@pytest.mark.parametrize(
    "items",
    [
        [risk(statement(), category="other")],
        [risk(statement(), assessment="EXTREME")],
        [risk(statement(kind="fact"))],
        [risk(statement(), statement())],
        [risk(statement())] * 6,
    ],
)
def test_invalid_risks(items):
    with pytest.raises(ValidationError):
        RiskAnalysis(risks=items)


def test_shared_facts_and_independent_nested_references(metrics):
    aliases = {"m01": "margin", "m02": "high"}
    analysis = risk_schema(list(aliases))(
        risks=[
            risk(
                statement("m01", "m02", ids=[DOC, DOC]),
                statement("m02", kind="scenario", text="Further declines could deepen losses."),
                category="business",
            ),
            risk(statement("m01"), assessment="LOW"),
        ]
    )
    resolve_aliases(analysis, aliases)
    facts, risks, limitations = verify_risks(metrics, analysis, [PASSAGE])
    assert not limitations
    assert [f.metric_refs for f in facts] == [["margin"], ["high"]]
    assert all(f.verification == "verified" for f in facts)
    first, second = risks
    assert first.interpretation.metric_refs == ["margin", "high"]
    assert first.interpretation.evidence_ids == [
        DOC,
        *facts[0].evidence_ids,
        *facts[1].evidence_ids,
    ]
    assert first.scenario.metric_refs == ["high"]
    assert first.scenario.evidence_ids == facts[1].evidence_ids
    assert first.scenario.verification == first.interpretation.verification == "unchecked"
    assert (
        second.assessment == "LOW" and second.interpretation.evidence_ids == facts[0].evidence_ids
    )
    finding = RiskFinding(subject="TEST", summary="", claims=facts, risks=risks)
    assert RiskFinding.model_validate_json(finding.model_dump_json()) == finding


def test_document_only_and_cited_fiscal_year():
    schema = risk_schema([])
    for name in ("RiskInterpretation", "RiskScenario"):
        assert (
            schema.model_json_schema()["$defs"][name]["properties"]["metric_refs"]["maxItems"] == 0
        )
    analysis = schema(
        risks=[risk(statement(ids=[DOC], text="FY2024 supply constraints."), category="external")]
    )
    resolve_aliases(analysis, {})
    facts, [item], limitations = verify_risks({}, analysis, [PASSAGE])
    assert not facts and not limitations and item.interpretation.verification == "unchecked"


@pytest.mark.parametrize("ref", ["m99", "margin", "high"])
def test_unknown_or_direct_keys_cannot_bypass_aliases(metrics, ref):
    analysis = RiskAnalysis(risks=[risk(statement(ref), statement("m01", kind="scenario"))])
    resolve_aliases(analysis, {"m01": "margin"})
    facts, [item], limitations = verify_risks(metrics, analysis)
    assert facts[0].verification == item.interpretation.verification == "unverified"
    assert item.scenario is None and limitations


def test_omissions_keep_risk_order_and_associations(metrics):
    metrics["gap"] = metrics["margin"].model_copy(
        update={"status": "unavailable", "value": None, "reason": "Missing revenue."}
    )
    analysis = RiskAnalysis(
        risks=[
            risk(statement("gap"), statement("margin", kind="scenario")),
            risk(statement("high"), statement("gap", kind="scenario"), "market", "UNKNOWN"),
            risk(statement("margin"), statement(ids=[DOC], kind="scenario"), assessment="MODERATE"),
        ]
    )
    _, [market, financial], limitations = verify_risks(metrics, analysis, [PASSAGE])
    assert limitations == ["Unavailable (operating_margin). Missing revenue."]
    assert market.category == "market" and market.assessment == "UNKNOWN"
    assert market.interpretation.metric_refs == ["high"] and market.scenario is None
    assert financial.assessment == "MODERATE" and financial.scenario.evidence_ids == [DOC]


@pytest.mark.parametrize("category", ["business", "external"])
def test_document_required_on_interpretation_itself(metrics, category):
    analysis = RiskAnalysis(
        risks=[risk(statement("margin"), statement(ids=[DOC], kind="scenario"), category)]
    )
    _, [item], limitations = verify_risks(metrics, analysis, [PASSAGE])
    assert item.interpretation.verification == "unverified"
    assert item.scenario is None and limitations


@pytest.mark.parametrize(
    "invalid",
    [
        statement(),
        statement("missing", text="Loss of 25%."),
        statement("margin", ids=[DOC, "ev_0000000000000000"], text="Cost USD 250."),
    ],
)
def test_unsupported_interpretation_suppresses_scenario(metrics, invalid):
    analysis = RiskAnalysis(risks=[risk(invalid, statement("high", kind="scenario"))])
    _, [item], limitations = verify_risks(metrics, analysis, [PASSAGE])
    assert item.interpretation.verification == "unverified"
    assert item.scenario is None and limitations == ["Risk 1 has an unsupported interpretation."]


@pytest.mark.parametrize(
    "scenario",
    [
        statement(kind="scenario"),
        statement("missing", kind="scenario", text="Losses could reach 10%."),
    ],
)
def test_rejected_scenario_preserves_supported_interpretation(metrics, scenario):
    text = "Below the 52-week closing high despite FY2024 profitability."
    analysis = RiskAnalysis(risks=[risk(statement("high", "margin", text=text), scenario)])
    _, [item], limitations = verify_risks(metrics, analysis)
    assert item.interpretation.verification == "unchecked"
    assert item.scenario.verification == "unverified" and limitations


def test_inline_references_and_scenario_warning(metrics):
    text = f"Supply of H20 [m01, {DOC}]"
    analysis = RiskAnalysis(
        risks=[
            risk(
                statement("m01", ids=[DOC], text=text),
                statement("m01", kind="scenario", text="If the 52-week high holds."),
            ),
            risk(
                statement("m01"), statement("m01", kind="scenario", text="Losses could reach 10%.")
            ),
        ]
    )
    resolve_aliases(analysis, {"m01": "high"})
    _, [first, second], limitations = verify_risks(metrics, analysis, [PASSAGE])
    assert first.interpretation.statement == text
    assert first.interpretation.verification == first.scenario.verification == "unchecked"
    assert second.scenario.verification == "unchecked"
    assert limitations == ["Review quantity in risk 2 scenario."]
