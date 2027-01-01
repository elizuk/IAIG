"""Constrain model references to a compact view of the offered metrics."""

from typing import Literal

from pydantic import Field, create_model

from app.models.schemas import (
    MAX_RISKS,
    AnnualPE,
    ClaimStatement,
    ClosingPrice,
    MetricAnalysis,
    MetricResult,
    RiskAnalysis,
    RiskStatement,
)


def _metric_refs(aliases: list[str]):
    # Constrain generation, but keep per-reference rejection for nonconforming responses.
    constraint = {"items": {"type": "string", "enum": aliases}} if aliases else {"maxItems": 0}
    return list[str], Field(json_schema_extra=constraint)


def analysis_schema[T: MetricAnalysis](base: type[T], aliases: list[str]) -> type[T]:
    refs = _metric_refs(aliases)
    statement = create_model("ClaimStatement", __base__=ClaimStatement, metric_refs=refs)
    return create_model(
        base.__name__,
        __base__=base,
        selected_metrics=refs,
        claims=(list[statement], ...),
    )


def risk_schema(aliases: list[str]) -> type[RiskAnalysis]:
    refs = _metric_refs(aliases)
    interpretation = create_model(
        "RiskInterpretation",
        __base__=ClaimStatement,
        kind=(Literal["interpretation"], ...),
        metric_refs=refs,
    )
    scenario = create_model(
        "RiskScenario", __base__=ClaimStatement, kind=(Literal["scenario"], ...), metric_refs=refs
    )
    risk = create_model(
        "RiskStatement",
        __base__=RiskStatement,
        interpretation=(interpretation, ...),
        scenario=(scenario | None, ...),
    )
    return create_model(
        "RiskAnalysis", __base__=RiskAnalysis, risks=(list[risk], Field(max_length=MAX_RISKS))
    )


def metric_entries(metrics: dict[str, MetricResult], aliases: dict[str, str]) -> dict:
    entries = {}
    for alias, ref in aliases.items():
        item = metrics[ref]
        entry = item.model_dump(
            mode="json",
            exclude_none=True,
            include={
                "metric",
                "period_end",
                "comparison_period_end",
                "report_date",
                "session_date",
                "value",
                "unit",
                "close",
                "currency",
                "fiscal_year",
                "period_start",
                "comparison_period_start",
                "status",
                "reason",
            },
        )
        entry.setdefault("status", "available")
        if isinstance(item, ClosingPrice):
            entry["metric"] = "close"
        if isinstance(item, AnnualPE) and item.price:
            entry["session_date"] = item.price.session_date.isoformat()
        entries[alias] = entry
    return entries


def resolve_aliases(analysis: MetricAnalysis | RiskAnalysis, aliases: dict[str, str]) -> None:
    def resolve(ref: str) -> str:
        # Unknown input must never pass through as a valid canonical key.
        if ref in aliases:
            return aliases[ref]
        if isinstance(analysis, RiskAnalysis) or ref in aliases.values():
            return f"invalid:{ref}"
        return ref

    if isinstance(analysis, RiskAnalysis):
        statements = analysis.statements()
    else:
        analysis.selected_metrics = [resolve(ref) for ref in analysis.selected_metrics]
        statements = analysis.claims
    for claim in statements:
        claim.metric_refs = [resolve(ref) for ref in claim.metric_refs]
