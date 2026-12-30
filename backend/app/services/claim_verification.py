"""Check citation coverage and literal numbers, without inferring meaning from prose."""

import re
from decimal import Decimal

from app.models.schemas import AnalysisContext, AnnualPE, Claim, ClaimStatement

_NUMBER = re.compile(r"[+-]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?|[+-]?\.\d+")
_SCALE = re.compile(r"\d\s*(?:thousand|million|billion|trillion|[kmbt])s?\b", re.I)


def verify_claims(context: AnalysisContext, claims: list[ClaimStatement]) -> list[Claim]:
    """Each value may have several independent sets of supporting sources."""
    support: dict[Decimal, list[tuple[str, set[str]]]] = {}
    known: set[str] = set()
    facts = list(context.financial_facts)
    for history in context.historical_facts.values():
        facts.extend(history)
    cover = context.instrument_verification
    if cover and cover.evidence:
        known.add(cover.evidence.evidence_id)
    price = context.closing_price
    if price and price.evidence:
        known.add(price.evidence.evidence_id)
        support.setdefault(price.close, []).append((price.currency, {price.evidence.evidence_id}))

    for indicator in context.indicators():
        facts.extend(indicator.inputs)
        sources = {item.evidence.evidence_id for item in indicator.inputs}
        if isinstance(indicator, AnnualPE):
            if indicator.split_check:
                known.add(indicator.split_check.evidence.evidence_id)
            if not indicator.price or not indicator.price.evidence or not sources:
                continue
            sources.add(indicator.price.evidence.evidence_id)
            known.add(indicator.price.evidence.evidence_id)
        if sources and indicator.status == "available" and indicator.value is not None:
            support.setdefault(indicator.value, []).append((indicator.unit, sources))
    for fact in facts:
        source = fact.evidence.evidence_id
        known.add(source)
        support.setdefault(fact.value, []).append((fact.unit, {source}))

    def check(claim: ClaimStatement) -> str:
        cited = set(claim.evidence_ids)
        if not cited or not cited <= known:
            return "unverified"
        text = re.sub(r"\bFY\s*\d{4}\b", "", claim.statement, flags=re.I).replace("−", "-")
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
        if matched and matched != cited:
            return "unverified"
        return "verified" if matched and claim.kind == "fact" else "unchecked"

    return [
        Claim(**claim.model_dump(exclude={"verification"}), verification=check(claim))
        for claim in claims
    ]
