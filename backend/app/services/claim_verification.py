"""Resolve metric selections from a snapshot. Model prose never verifies itself."""

import re
from decimal import Decimal
from hashlib import sha256

from app.models.schemas import (
    AnalysisContext,
    AnnualPE,
    BalanceSheetFact,
    Claim,
    ClaimStatement,
    ClosingPrice,
    Evidence,
    FinancialFact,
    FinancialIndicator,
    MarketIndicator,
    MetricAnalysis,
    MetricResult,
    RiskAnalysis,
    RiskItem,
)


def metric_lookup(
    context: AnalysisContext, *, include_market: bool = False
) -> dict[str, MetricResult]:
    """Index original objects by run, metric and date. Exclude ambiguous entries."""
    scope = f"{context.company.cik}:{context.listing.ticker}:{context.gathered_at.isoformat()}"
    run = sha256(scope.encode()).hexdigest()[:10]
    results: dict[str, MetricResult] = {}
    conflicts = set()

    def key_for(item: MetricResult) -> str:
        if isinstance(item, ClosingPrice):
            key = f"close:{item.session_date}"
        elif isinstance(item, MarketIndicator):
            key = f"{item.metric}:{item.period_start or 'undated'}:{item.period_end or 'undated'}"
        else:
            end = item.report_date if isinstance(item, BalanceSheetFact) else item.period_end
            key = f"{item.metric}:{end or 'undated'}"
            if isinstance(item, AnnualPE) and item.price:
                key += f":{item.price.session_date}"
            if isinstance(item, FinancialIndicator) and item.comparison_period_end:
                key += f":vs:{item.comparison_period_end}"
        return f"{run}:{key}"

    def add(item: MetricResult) -> None:
        ref = key_for(item)
        if ref in results and results[ref] != item:
            conflicts.add(ref)
        else:
            results.setdefault(ref, item)

    for fact in context.financial_facts:
        add(fact)
    for history in context.historical_facts.values():
        for fact in history:
            add(fact)
    if context.closing_price:
        add(context.closing_price)
    for indicator in context.indicators():
        add(indicator)
        for fact in indicator.inputs:
            add(fact)
    if include_market:
        for market in context.market_indicators:
            add(market)
    if conflicts:
        for item in context.indicators():
            if any(key_for(fact) in conflicts for fact in item.inputs):
                conflicts.add(key_for(item))
        for ref in conflicts:
            del results[ref]
    return results


def format_value(value: Decimal, unit: str) -> str:
    """Round only the display, retaining tiny nonzero amounts."""
    if unit == "USD" and value.copy_abs() >= 1_000_000_000:
        value = value / Decimal("1000000000")
        unit = "billion USD"
    text = f"{value:,.2f}"
    if value and value.copy_abs() <= Decimal("0.005"):
        text = str(value)
    suffix = {"%": "%", "ratio": ""}.get(unit, f" {unit}")
    return text + suffix


def metric_sources(item: MetricResult) -> list[str]:
    if isinstance(item, MarketIndicator):
        return [item.evidence.evidence_id] if item.supports_fact and item.evidence else []
    if not isinstance(item, FinancialIndicator):
        return [item.evidence.evidence_id] if item.evidence else []
    if item.status != "available" or item.value is None or not item.period_end:
        return []
    periods = {item.period_end}
    if item.comparison_period_end:
        periods.add(item.comparison_period_end)
    if periods != {
        i.report_date if isinstance(i, BalanceSheetFact) else i.period_end for i in item.inputs
    }:
        return []
    ids = [fact.evidence.evidence_id for fact in item.inputs]
    if isinstance(item, AnnualPE):
        price, check = item.price, item.split_check
        if (
            not price
            or not price.evidence
            or price.adjusted is not False
            or not check
            or not check.unchanged
            or (check.ticker, check.start, check.end)
            != (price.ticker, item.period_end, price.session_date)
            or len(item.inputs) != 1
            or item.inputs[0].metric != "diluted_eps"
        ):
            return []
        ids.extend([price.evidence.evidence_id, check.evidence.evidence_id])
    return list(dict.fromkeys(ids))


def _statement(item: MetricResult) -> str:
    if isinstance(item, ClosingPrice):
        return f"Close on {item.session_date} was {format_value(item.close, item.currency)}."
    label = item.metric.replace("_", " ").capitalize()
    if isinstance(item, AnnualPE):
        label = f"Annual P/E on {item.price.session_date}"
    end = item.report_date if isinstance(item, BalanceSheetFact) else item.period_end
    period = str(end)
    if isinstance(item, MarketIndicator):
        period = f"{item.period_start} to {end}"
    if isinstance(item, FinancialIndicator) and item.comparison_period_end:
        period += f" vs {item.comparison_period_end}"
    return f"{label} ({period}) was {format_value(item.value, item.unit)}."


def has_figures(text: str, years: set[int] | None = None, *, allow_52w_high: bool = False) -> bool:
    """Ignore only labels supported by this statement's references."""
    if allow_52w_high:
        text = re.sub(r"(?<![\w.$-])52-week (?:closing )?high\b", "", text, flags=re.I)
    for year in years or ():
        text = re.sub(rf"\bFY\s*{year}\b", "", text, flags=re.I)
    return any(char.isnumeric() for char in text)


def _metric_facts(
    metrics: dict[str, MetricResult], references: list[str]
) -> tuple[dict[str, Claim], list[str]]:
    facts: dict[str, Claim] = {}
    missing: dict[str, set[str]] = {}
    for ref in dict.fromkeys(references):
        item = metrics.get(ref)
        if isinstance(item, (FinancialIndicator, MarketIndicator)) and item.status == "unavailable":
            missing.setdefault(item.reason or "No reason supplied.", set()).add(item.metric)
            continue
        ids = metric_sources(item) if item else []
        facts[ref] = Claim(
            kind="fact",
            metric_refs=[ref],
            evidence_ids=ids,
            result=item,
            statement=_statement(item) if ids else "Unsupported metric reference.",
            verification="verified" if ids else "unverified",
        )

    limitations = [
        f"Unavailable ({', '.join(sorted(names))}). {reason}" for reason, names in missing.items()
    ]
    return facts, limitations


def _verify_statement(
    claim: ClaimStatement,
    facts: dict[str, Claim],
    document_ids: set[str],
    document_year: int | None,
) -> Claim | None:
    refs = [facts[key] for key in dict.fromkeys(claim.metric_refs) if key in facts]
    unavailable = any(key not in facts for key in claim.metric_refs)
    # Replace prose about missing data with the actual reasons. Keep suspicious
    # figures, mixed references and citations visible for rejection below.
    if unavailable and not refs and not claim.evidence_ids and not has_figures(claim.statement):
        return None
    ids = list(claim.evidence_ids)
    years = set()
    cites_high = False
    if document_year and document_ids.intersection(claim.evidence_ids):
        years.add(document_year)
    for fact in refs:
        ids.extend(fact.evidence_ids)
        item = fact.result
        if isinstance(item, MarketIndicator) and item.metric == "drawdown_from_52w_high":
            cites_high = True
        inputs = item.inputs if isinstance(item, FinancialIndicator) else [item]
        years.update(
            i.fiscal_year
            for i in inputs
            if isinstance(i, (FinancialFact, BalanceSheetFact)) and i.fiscal_year
        )
    supported = (
        bool(ids)
        and not unavailable
        and all(f.verification == "verified" for f in refs)
        and document_ids.issuperset(claim.evidence_ids)
        and (claim.kind != "fact" or bool(claim.evidence_ids))
        and not has_figures(
            claim.statement, years, allow_52w_high=cites_high and claim.kind == "interpretation"
        )
    )
    return Claim(
        statement=claim.statement,
        kind=claim.kind,
        metric_refs=claim.metric_refs,
        evidence_ids=list(dict.fromkeys(ids)),
        verification="unchecked" if supported else "unverified",
    )


def verify_claims(
    metrics: dict[str, MetricResult],
    analysis: MetricAnalysis,
    documents: list[Evidence] | None = None,
    document_year: int | None = None,
) -> tuple[list[Claim], list[str]]:
    document_ids = {source.evidence_id for source in documents or []}
    references = analysis.selected_metrics + [ref for c in analysis.claims for ref in c.metric_refs]
    facts, limitations = _metric_facts(metrics, references)
    claims = list(facts.values())
    for statement in analysis.claims:
        if claim := _verify_statement(statement, facts, document_ids, document_year):
            claims.append(claim)
    return claims, limitations


def verify_risks(
    metrics: dict[str, MetricResult],
    analysis: RiskAnalysis,
    documents: list[Evidence] | None = None,
    document_year: int | None = None,
) -> tuple[list[Claim], list[RiskItem], list[str]]:
    """Check resolved risks against offered metrics and this run's retrieved passages."""
    document_ids = {source.evidence_id for source in documents or []}
    references = [ref for c in analysis.statements() for ref in c.metric_refs]
    facts, limitations = _metric_facts(metrics, references)
    risks = []
    for risk in analysis.risks:
        interpretation = _verify_statement(risk.interpretation, facts, document_ids, document_year)
        if interpretation is None:
            continue
        index = len(risks) + 1
        scenario = None
        if risk.category in {"business", "external"} and not document_ids.intersection(
            risk.interpretation.evidence_ids
        ):
            interpretation.verification = "unverified"
            limitations.append(f"Risk {index} requires a retrieved filing citation.")
        elif interpretation.verification == "unverified":
            limitations.append(f"Risk {index} has an unsupported interpretation.")
        elif risk.scenario is not None:
            scenario = _verify_statement(risk.scenario, facts, document_ids, document_year)
            if scenario and scenario.verification == "unverified":
                limitations.append(f"Risk {index} has an unsupported scenario.")
        risks.append(
            RiskItem(
                category=risk.category,
                assessment=risk.assessment,
                interpretation=interpretation,
                scenario=scenario,
            )
        )
    return list(facts.values()), risks, limitations
