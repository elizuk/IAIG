"""Mark numerical claims that are not supported by the analysis context."""

import re
from decimal import Decimal, InvalidOperation

from app.models.schemas import AnalysisContext, Claim, Evidence, FinancialIndicator

_NUMBER = re.compile(r"-?\d+(?:\.\d+)?")


def verify_claims(context: AnalysisContext, claims: list[Claim]) -> list[Claim]:
    """Return claims marked verified or unverified against facts and indicators."""
    supported_numbers = _supported_numbers(context)
    known_evidence = _known_evidence_ids(context)
    verified: list[Claim] = []
    for claim in claims:
        status = "verified"
        if any(evidence_id not in known_evidence for evidence_id in claim.evidence_ids):
            status = "unverified"
        elif any(number not in supported_numbers for number in _claim_numbers(claim.statement)):
            status = "unverified"
        verified.append(claim.model_copy(update={"verification": status}))
    return verified


def _claim_numbers(statement: str) -> list[Decimal]:
    numbers: list[Decimal] = []
    for match in _NUMBER.findall(statement):
        try:
            value = Decimal(match)
        except InvalidOperation:
            continue
        if value == value.to_integral() and 1900 <= int(value) <= 2100:
            continue
        numbers.append(value)
    return numbers


def _supported_numbers(context: AnalysisContext) -> set[Decimal]:
    values: set[Decimal] = set()
    for fact in context.financial_facts:
        values.add(fact.value)
    for facts in context.historical_facts.values():
        for fact in facts:
            values.add(fact.value)
    if context.closing_price is not None:
        values.add(context.closing_price.close)
    for indicator in _indicators(context):
        if indicator.status == "available" and indicator.value is not None:
            values.add(indicator.value)
        for item in indicator.inputs:
            values.add(item.value)
    return values


def _indicators(context: AnalysisContext) -> list[FinancialIndicator]:
    indicators = [*context.performance, *context.financial_health, *context.cash_flow]
    if context.annual_pe is not None:
        indicators.append(context.annual_pe)
    return indicators


def _known_evidence_ids(context: AnalysisContext) -> set[str]:
    evidence: list[Evidence] = []
    for fact in context.financial_facts:
        evidence.append(fact.evidence)
    for facts in context.historical_facts.values():
        evidence.extend(fact.evidence for fact in facts)
    if context.closing_price is not None and context.closing_price.evidence is not None:
        evidence.append(context.closing_price.evidence)
    if (
        context.instrument_verification is not None
        and context.instrument_verification.evidence is not None
    ):
        evidence.append(context.instrument_verification.evidence)
    for indicator in _indicators(context):
        evidence.extend(item.evidence for item in indicator.inputs)
    if context.annual_pe is not None and context.annual_pe.price is not None:
        if context.annual_pe.price.evidence is not None:
            evidence.append(context.annual_pe.price.evidence)
    return {item.evidence_id for item in evidence}
