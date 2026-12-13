"""Single-period profitability calculations from normalized annual facts."""

from decimal import Context, DecimalException, localcontext

from app.models.schemas import CompanySnapshot, FinancialFact, FinancialIndicator


def _input_error(revenue: list[FinancialFact], income: list[FinancialFact], name: str) -> str | None:
    for metric, facts in (("revenue", revenue), (name, income)):
        if not facts:
            return f"Missing {metric}."
        if len(facts) > 1:
            return f"Multiple facts for {metric}."

    sales, earnings = revenue[0], income[0]
    if sales.value <= 0:
        return "Revenue must be positive."
    if sales.unit != earnings.unit:
        return "Units differ."
    if (
        sales.period_start >= sales.period_end
        or sales.period_start != earnings.period_start
        or sales.period_end != earnings.period_end
        or sales.fiscal_year != earnings.fiscal_year
        or sales.fiscal_period != earnings.fiscal_period
    ):
        return "Invalid or inconsistent fiscal periods."
    a, b = sales.evidence, earnings.evidence
    if (
        not (a.accession_number or "").strip()
        or a.accession_number != b.accession_number
        or a.filed_on is None
        or a.filed_on != b.filed_on
        or a.url != b.url
    ):
        return "Missing or inconsistent filing references."
    return None


def calculate_profitability(snapshot: CompanySnapshot) -> list[FinancialIndicator]:
    """Return net and operating margins independently, retaining all candidate facts."""
    revenue = [f for f in snapshot.financial_facts if f.metric == "revenue"]
    results = []
    for metric, name in (("net_profit_margin", "net_income"), ("operating_margin", "operating_income")):
        income = [f for f in snapshot.financial_facts if f.metric == name]
        inputs = income + revenue
        periods = {(f.period_start, f.period_end) for f in inputs}
        start, end = next(iter(periods)) if len(periods) == 1 else (None, None)
        if start is not None and start >= end:
            start = end = None

        reason = _input_error(revenue, income, name)
        value = None
        if reason is None:
            try:
                with localcontext(Context(prec=28)):
                    value = income[0].value * 100 / revenue[0].value
            except DecimalException:
                reason = "Margin exceeds decimal arithmetic limits."

        results.append(FinancialIndicator(
            metric=metric,
            value=value,
            period_start=start,
            period_end=end,
            formula=f"{name} / revenue * 100",
            inputs=inputs,
            status="unavailable" if reason else "available",
            reason=reason,
        ))
    return results
