"""Deterministic indicators from normalized SEC facts."""

from datetime import date
from decimal import Context, DecimalException, localcontext

from app.models.schemas import (
    AnnualPE,
    SplitCheck,
    BalanceSheetFact,
    BalanceSheetMetric,
    CompanySnapshot,
    DataIssue,
    FinancialFact,
    FinancialIndicator,
)


def _balance_error(
    inputs: list[BalanceSheetFact],
    required: tuple[BalanceSheetMetric, ...],
    limitations: dict[BalanceSheetMetric, str],
) -> str | None:
    for metric in required:
        if metric in limitations:
            return limitations[metric] or f"Unsupported {metric}."
        count = sum(f.metric == metric for f in inputs)
        if count != 1:
            return f"Missing {metric}." if not count else f"Ambiguous {metric}."

    first = inputs[0]
    if first.fiscal_year is None or any(f.fiscal_year != first.fiscal_year for f in inputs):
        return "Missing or inconsistent fiscal years."
    if any(f.report_date != first.report_date or f.unit != "USD" for f in inputs):
        return "Incompatible reporting dates or units."
    source = first.evidence
    if not (source.accession_number or "").strip() or source.filed_on is None:
        return "Missing filing reference."
    if any(
        f.evidence.accession_number != source.accession_number
        or f.evidence.filed_on != source.filed_on
        or f.evidence.url != source.url
        for f in inputs
    ):
        return "Inconsistent filing references."
    return None


def calculate_financial_health(
    facts: list[BalanceSheetFact],
    limitations: dict[BalanceSheetMetric, str],
    *,
    report_date: date | None = None,
) -> list[FinancialIndicator]:
    """Keep the selected filing date boundary even when all balances are absent."""
    debt = ("short_term_borrowings", "long_term_debt_current", "long_term_debt_noncurrent")
    results = []
    for metric, required, formula, unit in (
        ("total_debt", debt, " + ".join(debt), "USD"),
        (
            "net_debt",
            debt + ("cash_and_cash_equivalents",),
            "total_debt - cash_and_cash_equivalents",
            "USD",
        ),
        (
            "debt_to_equity",
            debt + ("shareholders_equity",),
            "total_debt / shareholders_equity",
            "ratio",
        ),
        (
            "current_ratio",
            ("current_assets", "current_liabilities"),
            "current_assets / current_liabilities",
            "ratio",
        ),
    ):
        inputs = [f for name in required for f in facts if f.metric == name]
        dates = {f.report_date for f in inputs or facts}
        reason = _balance_error(inputs, required, limitations)
        if report_date is not None and any(f.report_date != report_date for f in inputs):
            reason = "Balance date differs from the selected reporting date."
        value = None
        if reason is None and unit == "ratio" and inputs[-1].value <= 0:
            reason = f"{required[-1]} must be positive."
        if reason is None:
            try:
                with localcontext(Context(prec=28)):
                    if metric == "current_ratio":
                        value = inputs[0].value / inputs[1].value
                    else:
                        total = sum(f.value for f in inputs if f.metric in debt)
                        if metric == "net_debt":
                            value = total - inputs[-1].value
                        elif metric == "debt_to_equity":
                            value = total / inputs[-1].value
                        else:
                            value = total
            except DecimalException:
                reason = "Balance calculation exceeds decimal arithmetic limits."
        results.append(
            FinancialIndicator(
                metric=metric,
                value=value,
                unit=unit,
                period_end=report_date or (next(iter(dates)) if len(dates) == 1 else None),
                formula=formula,
                inputs=inputs,
                status="unavailable" if reason else "available",
                reason=reason,
            )
        )
    return results


def _input_error(
    revenue: list[FinancialFact], income: list[FinancialFact], name: str
) -> str | None:
    for metric, facts in (("revenue", revenue), (name, income)):
        if not facts:
            return f"Missing {metric}."
        if len(facts) > 1:
            return f"Multiple facts for {metric}."

    sales, earnings = revenue[0], income[0]
    if sales.value <= 0:
        return "Revenue must be positive."
    return _matching_annual_inputs_error(sales, earnings)


def _matching_annual_inputs_error(first: FinancialFact, other: FinancialFact) -> str | None:
    if first.unit != other.unit:
        return "Units differ."
    if (
        first.period_start >= first.period_end
        or first.period_start != other.period_start
        or first.period_end != other.period_end
        or first.fiscal_year != other.fiscal_year
        or first.fiscal_period != other.fiscal_period
    ):
        return "Invalid or inconsistent fiscal periods."
    a, b = first.evidence, other.evidence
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
    return _margins(snapshot.financial_facts)


def _annual_error(fact: FinancialFact, end: date) -> str | None:
    if fact.unit != "USD":
        return "Expected USD amounts."
    if (
        fact.fiscal_period != "FY"
        or fact.period_end != end
        or not 350 <= (end - fact.period_start).days <= 380
    ):
        return f"Expected an annual period ending {end}."
    if not (fact.evidence.accession_number or "").strip() or fact.evidence.filed_on is None:
        return f"Missing filing reference for {end}."
    return None


def _period_start(facts: list[FinancialFact], end: date) -> date | None:
    starts = {f.period_start for f in facts if f.period_end == end and f.period_start < end}
    return next(iter(starts)) if len(starts) == 1 else None


def calculate_cash_flow(facts: list[FinancialFact], report_date: date) -> list[FinancialIndicator]:
    """Calculate annual FCF and margin from one normalized reporting period."""
    operating = [f for f in facts if f.metric == "operating_cash_flow"]
    capex = [f for f in facts if f.metric == "capital_expenditure"]
    revenue = [f for f in facts if f.metric == "revenue"]
    inputs = operating + capex
    if len(operating) != 1:
        reason = "Missing or ambiguous operating cash flow."
    elif len(capex) != 1:
        reason = "Missing or ambiguous capital expenditure."
    elif capex[0].value < 0:
        reason = "Capital expenditure must be a nonnegative payment."
    else:
        reason = _annual_error(operating[0], report_date) or _matching_annual_inputs_error(
            operating[0], capex[0]
        )

    fcf = None
    if reason is None:
        try:
            with localcontext(Context(prec=28)):
                fcf = operating[0].value - capex[0].value
        except DecimalException:
            reason = "Free cash flow exceeds decimal arithmetic limits."
    amount = FinancialIndicator(
        metric="free_cash_flow",
        unit="USD",
        formula="operating_cash_flow - capital_expenditure",
        value=fcf,
        period_start=_period_start(inputs or facts, report_date),
        period_end=report_date,
        inputs=inputs,
        status="unavailable" if reason else "available",
        reason=reason,
    )

    margin = None
    reason = reason or _input_error(revenue, operating, "operating_cash_flow")
    if reason is None:
        try:
            with localcontext(Context(prec=28)):
                margin = fcf * 100 / revenue[0].value
        except DecimalException:
            reason = "Free cash flow margin exceeds decimal arithmetic limits."
    return [
        amount,
        FinancialIndicator(
            metric="free_cash_flow_margin",
            unit="%",
            formula="free_cash_flow / revenue * 100",
            value=margin,
            period_start=_period_start(inputs + revenue, report_date),
            period_end=report_date,
            inputs=inputs + revenue,
            status="unavailable" if reason else "available",
            reason=reason,
        ),
    ]


def _margins(
    facts: list[FinancialFact], report_date: date | None = None
) -> list[FinancialIndicator]:
    revenue = [f for f in facts if f.metric == "revenue"]
    results = []
    for metric, name in (
        ("net_profit_margin", "net_income"),
        ("operating_margin", "operating_income"),
    ):
        income = [f for f in facts if f.metric == name]
        inputs = income + revenue
        reason = _input_error(revenue, income, name)
        if report_date is not None:
            end = report_date
            start = _period_start(inputs or facts, end)
            if reason is None:
                reason = _annual_error(revenue[0], end)
        else:
            periods = {(f.period_start, f.period_end) for f in inputs}
            start, end = next(iter(periods)) if len(periods) == 1 else (None, None)
            if start is not None and start >= end:
                start = end = None
        value = None
        if reason is None:
            try:
                with localcontext(Context(prec=28)):
                    value = income[0].value * 100 / revenue[0].value
            except DecimalException:
                reason = "Margin exceeds decimal arithmetic limits."

        results.append(
            FinancialIndicator(
                metric=metric,
                value=value,
                period_start=start,
                period_end=end,
                formula=f"{name} / revenue * 100",
                inputs=inputs,
                status="unavailable" if reason else "available",
                reason=reason,
            )
        )
    return results


def _comparison_error(
    current: list[FinancialFact],
    previous: list[FinancialFact],
    end: date,
    prior_end: date,
    name: str,
) -> str | None:
    for candidates, period in ((current, end), (previous, prior_end)):
        if len(candidates) != 1:
            problem = "Missing" if not candidates else "Ambiguous"
            return f"{problem} {name} for {period}."
        error = _annual_error(candidates[0], period)
        if error:
            return error

    now, prior = current[0], previous[0]
    if (
        now.fiscal_year != prior.fiscal_year + 1
        or (now.period_start - prior_end).days != 1
        or not 350 <= (end - prior_end).days <= 380
    ):
        return "Fiscal years or reporting dates are not consecutive."
    if name == "revenue" and (prior.value <= 0 or now.value < 0):
        return "Previous revenue must be positive and current revenue nonnegative."
    return None


def calculate_historical_performance(
    history: dict[date, tuple[list[FinancialFact], list[DataIssue]]],
) -> list[FinancialIndicator]:
    """Return margins and adjacent annual comparisons, newest reporting date first."""
    results = []
    dates = sorted(history, reverse=True)
    for index, end in enumerate(dates):
        facts, _ = history[end]
        results.extend(_margins(facts, end))
        if index + 1 == len(dates):
            break

        prior_end = dates[index + 1]
        prior_facts, issues = history[prior_end]
        # The normalizer records a gap on the older side of this pair only.
        gap = next((i.message for i in issues if i.code == "nonconsecutive_periods"), None)
        for name, metric in (
            ("revenue", "revenue_growth_yoy"),
            ("net_income", "net_income_change"),
            ("operating_income", "operating_income_change"),
        ):
            current = [f for f in facts if f.metric == name]
            previous = [f for f in prior_facts if f.metric == name]
            reason = gap or _comparison_error(current, previous, end, prior_end, name)
            growth = name == "revenue"
            formula = f"current_{name} - previous_{name}"
            value = None
            if reason is None:
                try:
                    with localcontext(Context(prec=28)):
                        difference = current[0].value - previous[0].value
                        value = difference * 100 / previous[0].value if growth else difference
                except DecimalException:
                    reason = "Change exceeds decimal arithmetic limits."

            results.append(
                FinancialIndicator(
                    metric=metric,
                    value=value,
                    unit="%" if growth else "USD",
                    period_start=_period_start(current or facts, end),
                    period_end=end,
                    comparison_period_start=_period_start(previous or prior_facts, prior_end),
                    comparison_period_end=prior_end,
                    formula=f"({formula}) / previous_revenue * 100" if growth else formula,
                    inputs=current + previous,
                    status="unavailable" if reason else "available",
                    reason=reason,
                )
            )
    return results


def valuation_input_error(snapshot: CompanySnapshot, eps: FinancialFact | None) -> str | None:
    price = snapshot.closing_price
    cover = snapshot.instrument_verification
    instrument = snapshot.instrument
    if eps is None:
        return "Missing annual diluted EPS."
    if eps.metric != "diluted_eps" or eps.unit != "USD/shares":
        return "Expected annual diluted EPS in USD/shares."
    if eps.value <= 0:
        return "Annual diluted EPS must be positive."
    if price is None:
        return "Missing closing price."
    if price.currency != "USD":
        return "Price currency must match USD earnings."
    if (
        not instrument
        or not cover
        or cover.status != "confirmed"
        or cover.instrument_type != "common_stock"
        or not (price.ticker == instrument.ticker == snapshot.listing.ticker == cover.ticker)
        or instrument.exchange != snapshot.listing.exchange
    ):
        return "Instrument identity mismatch."
    if not cover.single_common_class or not cover.security_title:
        return "Cannot match issuer-wide EPS to a unique common share class."
    if (
        not price.evidence
        or not cover.evidence
        or not eps.evidence.accession_number
        or eps.evidence.accession_number != cover.evidence.accession_number
        or eps.evidence.url != cover.evidence.url
        or not eps.evidence.filed_on
        or eps.evidence.filed_on != cover.evidence.filed_on
    ):
        return "Missing or inconsistent price or filing evidence."
    if price.session_date < eps.evidence.filed_on or eps.evidence.filed_on < eps.period_end:
        return "Annual filing unavailable at the price date."
    if price.adjusted is not False:
        return "Unadjusted close not confirmed."
    return None


def calculate_annual_pe(
    snapshot: CompanySnapshot,
    eps: FinancialFact | None,
    splits: SplitCheck | None = None,
    reason: str | None = None,
) -> AnnualPE:
    """Compare the unadjusted close with annual diluted EPS on the same share basis."""
    price = snapshot.closing_price
    value = None
    reason = reason or valuation_input_error(snapshot, eps)
    if not reason and price and eps:
        if not splits or (splits.ticker, splits.start, splits.end) != (
            price.ticker,
            eps.period_end,
            price.session_date,
        ):
            reason = "Split history not verified for this listing and period."
        elif not splits.unchanged:
            reason = "Split or stock dividend in the comparison window."
        else:
            try:
                with localcontext(Context(prec=28)):
                    value = price.close / eps.value
            except DecimalException:
                reason = "Annual P/E calculation failed."
    return AnnualPE(
        value=value,
        price=price,
        inputs=[eps] if eps else [],
        period_start=eps.period_start if eps else None,
        period_end=eps.period_end if eps else None,
        status="unavailable" if reason else "available",
        reason=reason,
        split_check=splits,
    )
