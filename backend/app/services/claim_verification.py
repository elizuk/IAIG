"""Check citation coverage and literal numbers, without inferring meaning from prose."""

import re
from datetime import date
from decimal import Decimal

from app.models.schemas import (
    AnalysisContext,
    AnnualPE,
    Claim,
    ClaimStatement,
    Evidence,
    FinancialFact,
)

_ISO_DATE = re.compile(r"\b\d{4}-\d{2}-\d{2}\b")

_NUMBER = re.compile(r"[+-]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?|[+-]?\.\d+")
_SCALE = re.compile(r"\d\s*(?:thousand|million|billion|trillion|[kmbt])s?\b", re.I)


def verify_claims(
    context: AnalysisContext, claims: list[ClaimStatement], documents: list[Evidence] | None = None
) -> list[Claim]:
    """Each value may have several independent sets of supporting sources."""
    support: dict[Decimal, list[tuple[str, set[str]]]] = {}
    dates: dict[str, set[str]] = {}

    def register(evidence: Evidence, *period: date) -> str:
        dates.setdefault(evidence.evidence_id, set()).update(
            day.isoformat() for day in (*period, evidence.filed_on) if day
        )
        return evidence.evidence_id

    document_ids = {register(source) for source in documents or []}
    facts = list(context.financial_facts)
    for history in context.historical_facts.values():
        facts.extend(history)
    cover = context.instrument_verification
    if cover and cover.evidence:
        register(cover.evidence)
    price = context.closing_price
    if price and price.evidence:
        register(price.evidence, price.session_date)
        support.setdefault(price.close, []).append((price.currency, {price.evidence.evidence_id}))

    for indicator in context.indicators():
        facts.extend(indicator.inputs)
        sources = {item.evidence.evidence_id for item in indicator.inputs}
        if isinstance(indicator, AnnualPE):
            if indicator.split_check:
                register(indicator.split_check.evidence)
            if not indicator.price or not indicator.price.evidence or not sources:
                continue
            sources.add(register(indicator.price.evidence, indicator.price.session_date))
        if sources and indicator.status == "available" and indicator.value is not None:
            support.setdefault(indicator.value, []).append((indicator.unit, sources))
    for fact in facts:
        period = (
            (fact.period_start, fact.period_end)
            if isinstance(fact, FinancialFact)
            else (fact.report_date,)
        )
        source = register(fact.evidence, *period)
        support.setdefault(fact.value, []).append((fact.unit, {source}))

    def check(claim: ClaimStatement) -> str:
        cited = set(claim.evidence_ids)
        if not cited or not cited <= dates.keys():
            return "unverified"
        text = claim.statement.replace("−", "-")
        cited_dates = {day for key in cited for day in dates[key]}
        if not cited_dates.issuperset(_ISO_DATE.findall(text)):
            return "unverified"
        text = re.sub(r"\bFY\s*\d{4}\b", "", _ISO_DATE.sub(" ", text), flags=re.I)
        if _SCALE.search(text):
            return "unverified"
        matched = set()
        for token in _NUMBER.finditer(text):
            number = Decimal(token.group().replace(",", ""))
            percent = text[token.end() :].lstrip().startswith("%")
            options = [
                ids
                for unit, ids in support.get(number, [])
                if ids <= cited and (not percent or unit == "%")
            ]
            if not options:
                return "unverified"
            matched.update(*options)
        if matched and matched != cited - document_ids:
            return "unverified"
        if cited & document_ids:
            return "unchecked"
        return "verified" if matched and claim.kind == "fact" else "unchecked"

    return [
        Claim(**claim.model_dump(exclude={"verification"}), verification=check(claim))
        for claim in claims
    ]
