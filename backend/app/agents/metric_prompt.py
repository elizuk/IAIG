"""Constrain model references to a compact view of the offered metrics."""

from pydantic import Field, create_model

from app.models.schemas import AnnualPE, ClaimStatement, ClosingPrice, MetricAnalysis, MetricResult


def analysis_schema[T: MetricAnalysis](base: type[T], aliases: list[str]) -> type[T]:
    # Constrain generation, but keep per-reference rejection for nonconforming responses.
    constraint = {"items": {"type": "string", "enum": aliases}} if aliases else {"maxItems": 0}
    refs = (list[str], Field(json_schema_extra=constraint))
    statement = create_model("ClaimStatement", __base__=ClaimStatement, metric_refs=refs)
    return create_model(
        base.__name__,
        __base__=base,
        selected_metrics=refs,
        claims=(list[statement], ...),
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


def resolve_aliases(analysis: MetricAnalysis, aliases: dict[str, str]) -> None:
    def resolve(ref: str) -> str:
        # Unknown input must never pass through as a valid canonical key.
        return aliases.get(ref, f"invalid:{ref}" if ref in aliases.values() else ref)

    analysis.selected_metrics = [resolve(ref) for ref in analysis.selected_metrics]
    for claim in analysis.claims:
        claim.metric_refs = [resolve(ref) for ref in claim.metric_refs]
