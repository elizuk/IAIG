"""Schemas for HTTP responses, company and instrument data, and the agent scaffold."""

import re
from datetime import date, datetime
from decimal import Decimal
from hashlib import sha256
from typing import Literal

from pydantic import (
    BaseModel,
    Field,
    HttpUrl,
    ValidationInfo,
    computed_field,
    field_validator,
    model_validator,
)


class HealthResponse(BaseModel):
    """Liveness response used by Compose and Streamlit."""

    status: str = Field(examples=["ok"])


class DependencyStatus(BaseModel):
    """Database connectivity and configuration flags for other dependencies."""

    database: str
    qdrant: str
    llm: str
    embeddings: str
    market_data: str


class StatusResponse(BaseModel):
    """Application metadata and dependency states returned by ``/api/v1/status``."""

    name: str
    version: str
    environment: str
    dependencies: DependencyStatus


# Company lookup and instrument verification


class CompanyListing(BaseModel):
    """A catalog entry linking a listed ticker and exchange to an SEC registrant."""

    name: str = Field(min_length=1)
    ticker: str = Field(min_length=1)
    exchange: str = Field(min_length=1)
    # A CIK is stored as text to preserve the leading zeros used by SEC APIs.
    cik: str = Field(pattern=r"^[0-9]{10}$")


class CompanyIdentity(BaseModel):
    """The SEC registrant associated with filings and company-level financial facts."""

    cik: str = Field(pattern=r"^[0-9]{10}$")
    name: str = Field(min_length=1)


class InstrumentIdentity(BaseModel):
    """The specific common-stock listing used for instrument-level prices in UC1."""

    ticker: str = Field(min_length=1)
    exchange: str = Field(min_length=1)
    instrument_type: Literal["common_stock"]


class Evidence(BaseModel):
    """Source URL with optional filing and location details for tracing a claim."""

    source: str = Field(min_length=1)
    url: HttpUrl
    accession_number: str | None = None
    filed_on: date | None = None
    locator: str | None = None

    @computed_field
    @property
    def evidence_id(self) -> str:
        """Identical source locations share one citation across indicator inputs."""
        key = (self.source, str(self.url), self.accession_number, self.filed_on, self.locator)
        return "ev_" + sha256(repr(key).encode()).hexdigest()[:16]


class ClosingPrice(BaseModel):
    """Unadjusted market close for one instrument and trade date."""

    ticker: str = Field(min_length=1)
    close: Decimal = Field(gt=0, allow_inf_nan=False)
    adjusted: bool | None = None
    currency: str
    session_date: date
    source: str
    evidence: Evidence | None = None


class InstrumentVerification(BaseModel):
    """Result of classifying a ticker from one SEC filing cover page.

    ``unsupported`` means the filing identifies a class outside UC1.
    ``unconfirmed`` means the filing did not establish an eligible class.
    """

    ticker: str = Field(min_length=1)
    status: Literal["confirmed", "unsupported", "unconfirmed"]
    exchange: str | None = None
    instrument_type: Literal["common_stock"] | None = None
    single_common_class: bool = False
    security_title: str | None = None
    incorporation_jurisdiction: str | None = None
    evidence: Evidence | None = None


FinancialMetric = Literal[
    "revenue",
    "net_income",
    "operating_income",
    "operating_cash_flow",
    "capital_expenditure",
    "diluted_eps",
]


class FinancialFact(BaseModel):
    """A reported financial amount for one fiscal year."""

    metric: FinancialMetric
    value: Decimal = Field(allow_inf_nan=False)
    unit: Literal["USD", "USD/shares"]
    period_start: date
    period_end: date
    fiscal_year: int
    fiscal_period: Literal["FY"]
    evidence: Evidence

    @field_validator("unit")
    @classmethod
    def validate_unit(cls, unit: str, info: ValidationInfo) -> str:
        metric = info.data.get("metric")
        expected = "USD/shares" if metric == "diluted_eps" else "USD"
        if unit != expected:
            raise ValueError(f"{metric} requires {expected}")
        return unit


BalanceSheetMetric = Literal[
    "total_assets",
    "current_assets",
    "total_liabilities",
    "current_liabilities",
    "shareholders_equity",
    "cash_and_cash_equivalents",
    "short_term_borrowings",
    "commercial_paper",
    "long_term_debt_current",
    "long_term_debt_noncurrent",
]


class BalanceSheetFact(BaseModel):
    """A reported USD balance at the annual reporting date."""

    metric: BalanceSheetMetric
    value: Decimal = Field(allow_inf_nan=False)
    unit: Literal["USD"]
    report_date: date
    fiscal_year: int | None = None
    evidence: Evidence

    @model_validator(mode="after")
    def validate_balance(self) -> "BalanceSheetFact":
        if self.metric != "shareholders_equity" and self.value < 0:
            raise ValueError("Only shareholders' equity may be negative")
        return self


IndicatorMetric = Literal[
    "net_profit_margin",
    "operating_margin",
    "revenue_growth_yoy",
    "net_income_change",
    "operating_income_change",
    "total_debt",
    "net_debt",
    "debt_to_equity",
    "current_ratio",
    "annual_pe",
    "free_cash_flow",
    "free_cash_flow_margin",
]


class FinancialIndicator(BaseModel):
    """One financial result with the reported facts considered for it."""

    metric: IndicatorMetric
    value: Decimal | None = Field(allow_inf_nan=False)
    unit: Literal["%", "USD", "ratio"] = "%"
    period_start: date | None = None
    period_end: date | None = None
    comparison_period_start: date | None = None
    comparison_period_end: date | None = None
    formula: str
    inputs: list[FinancialFact | BalanceSheetFact]
    status: Literal["available", "unavailable"]
    reason: str | None = None

    @model_validator(mode="after")
    def validate_result(self) -> "FinancialIndicator":
        if self.metric in ("debt_to_equity", "current_ratio", "annual_pe"):
            expected_unit = "ratio"
        elif self.metric in (
            "net_income_change",
            "operating_income_change",
            "total_debt",
            "net_debt",
            "free_cash_flow",
        ):
            expected_unit = "USD"
        else:
            expected_unit = "%"
        if self.unit != expected_unit:
            raise ValueError(f"{self.metric} requires {expected_unit}")
        if self.status == "available":
            if self.value is None or self.reason is not None:
                raise ValueError("Available indicators require a value and no reason")
        elif self.value is not None or not (self.reason or "").strip():
            raise ValueError("Unavailable indicators require a reason and no value")
        return self


class SplitCheck(BaseModel):
    ticker: str
    start: date
    end: date
    unchanged: bool
    evidence: Evidence


class AnnualPE(FinancialIndicator):
    metric: Literal["annual_pe"] = "annual_pe"
    unit: Literal["ratio"] = "ratio"
    formula: str = "Unadjusted close / annual diluted EPS (not TTM)"
    price: ClosingPrice | None
    split_check: SplitCheck | None = None


MarketMetric = Literal[
    "price_return_1m",
    "price_return_3m",
    "price_return_1y",
    "annualized_volatility_1y",
    "max_drawdown_1y",
    "drawdown_from_52w_high",
]


class MarketIndicator(BaseModel):
    metric: MarketMetric
    value: Decimal | None = Field(allow_inf_nan=False)
    unit: Literal["%"] = "%"
    period_start: date | None
    period_end: date | None
    observations: int
    formula: str
    evidence: Evidence
    status: Literal["available", "unavailable"]
    reason: str | None = None

    @property
    def supports_fact(self) -> bool:
        return (
            self.status == "available"
            and self.value is not None
            and self.reason is None
            and self.period_start is not None
            and self.period_end is not None
            and self.period_start < self.period_end
            and self.observations >= 2
        )


class DataIssue(BaseModel):
    component: Literal["instrument", "market", "financials"]
    code: str
    message: str
    metric: FinancialMetric | None = None
    period_end: date | None = None

    @computed_field
    @property
    def category(self) -> Literal["missing", "conflicting", "stale", "unsupported"]:
        if self.code in {"stale_price", "stale_annual"}:
            return "stale"
        if self.code in {
            "ambiguous_filing",
            "conflicting_facts",
            "conflicting_periods",
            "conflicting_market_history",
            "invalid_response",
        }:
            return "conflicting"
        if self.code in {"unsupported_instrument", "invalid_capex", "nonconsecutive_periods"}:
            return "unsupported"
        return "missing"


class CompanySnapshot(BaseModel):
    """One acquisition result keyed by registrant and verified instrument."""

    gathered_at: datetime
    company: CompanyIdentity
    listing: CompanyListing
    instrument: InstrumentIdentity | None = None
    instrument_verification: InstrumentVerification | None = None
    closing_price: ClosingPrice | None = None
    financial_facts: list[FinancialFact] = Field(default_factory=list)
    financial_health: list[FinancialIndicator] = Field(default_factory=list)
    annual_pe: AnnualPE | None = None
    cash_flow: list[FinancialIndicator] = Field(default_factory=list)
    issues: list[DataIssue] = Field(default_factory=list)


FinancialResult = AnnualPE | FinancialIndicator | FinancialFact | BalanceSheetFact | ClosingPrice
MetricResult = FinancialResult | MarketIndicator


class AnalysisContext(CompanySnapshot):
    """The snapshot with annual comparisons and optional market indicators."""

    historical_facts: dict[date, list[FinancialFact]] = Field(default_factory=dict)
    performance: list[FinancialIndicator] = Field(default_factory=list)
    market_indicators: list[MarketIndicator] = Field(default_factory=list)

    def indicators(self) -> list[FinancialIndicator]:
        results = [*self.performance, *self.financial_health, *self.cash_flow]
        if self.annual_pe is not None:
            results.append(self.annual_pe)
        return results


class AnalysisRequest(BaseModel):
    """Company name or ticker, with the shared snapshot when an analysis has one."""

    subject: str = Field(min_length=1)
    context: AnalysisContext | None = None


# Contracts used by the placeholder agent workflow


_EVIDENCE_ID = r"^ev_[0-9a-f]{16}$"


class ClaimStatement(BaseModel, extra="forbid"):
    """Raw model statement. Citation failures are evaluated per claim."""

    statement: str = Field(min_length=1)
    kind: Literal["fact", "interpretation", "scenario"]
    metric_refs: list[str]
    evidence_ids: list[str] = Field(
        json_schema_extra={"items": {"type": "string", "pattern": _EVIDENCE_ID}}
    )


class Claim(ClaimStatement):
    metric_refs: list[str] = Field(default_factory=list)
    result: MetricResult | None = Field(default=None, exclude_if=lambda value: value is None)
    evidence_ids: list[str] = Field(default_factory=list)
    verification: Literal["unchecked", "verified", "unverified"] = "unchecked"

    @model_validator(mode="after")
    def validate_evidence(self) -> "Claim":
        if self.verification == "unverified":
            return self
        if self.verification == "verified" and (
            self.kind != "fact" or self.result is None or len(self.metric_refs) != 1
        ):
            raise ValueError("Verified facts require one resolved metric result.")
        if self.verification == "verified" and isinstance(self.result, MarketIndicator):
            if not self.result.supports_fact or self.evidence_ids != [
                self.result.evidence.evidence_id
            ]:
                raise ValueError(
                    "Verified market facts require a dated result and its series evidence."
                )
        if self.kind == "fact" and not self.evidence_ids:
            raise ValueError("A fact requires at least one evidence id.")
        if any(not re.fullmatch(_EVIDENCE_ID, item) for item in self.evidence_ids):
            raise ValueError("Evidence ids use the ev_ prefix and 16 hexadecimal characters.")
        return self


class AgentFinding(BaseModel):
    """Shared result fields for each node in the current workflow scaffold."""

    agent: str
    subject: str
    summary: str
    status: str = "placeholder"
    claims: list[Claim] = Field(default_factory=list)


class MetricAnalysis(BaseModel, extra="forbid"):
    summary: str = Field(min_length=1)
    selected_metrics: list[str]
    claims: list[ClaimStatement]


class FundamentalAnalysis(MetricAnalysis):
    """Structured model output for one fundamental assessment."""


class RetrievalReport(BaseModel):
    calls: int = 0
    index_reused: bool | None = None
    version: str | None = None
    sources: list[Evidence] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)


class FundamentalFinding(AgentFinding):
    """Output from the company fundamentals branch."""

    agent: str = "fundamental"
    limitations: list[str] = Field(default_factory=list, exclude_if=lambda value: not value)
    retrieval: RetrievalReport | None = Field(default=None, exclude_if=lambda value: value is None)


class MarketFinding(AgentFinding):
    """Output from the market context branch."""

    agent: str = "market"
    limitations: list[str] = Field(default_factory=list, exclude_if=lambda value: not value)


MAX_RISKS = 5


class RiskStatement(BaseModel, extra="forbid"):
    """One exposure and the model's unchecked assessment of downside materiality."""

    category: Literal["financial", "business", "market", "external"]
    assessment: Literal["LOW", "MODERATE", "HIGH", "UNKNOWN"]
    interpretation: ClaimStatement
    scenario: ClaimStatement | None = None

    @model_validator(mode="after")
    def validate_kinds(self) -> "RiskStatement":
        if self.interpretation.kind != "interpretation":
            raise ValueError("A risk requires an interpretation.")
        if self.scenario is not None and self.scenario.kind != "scenario":
            raise ValueError("A downside scenario must have kind scenario.")
        return self


class RiskAnalysis(BaseModel, extra="forbid"):
    """Raw exposures in descending order of materiality, or none for abstention."""

    risks: list[RiskStatement] = Field(max_length=MAX_RISKS)

    def statements(self) -> list[ClaimStatement]:
        return [
            statement
            for risk in self.risks
            for statement in (risk.interpretation, risk.scenario)
            if statement is not None
        ]


class RiskItem(RiskStatement):
    interpretation: Claim
    scenario: Claim | None = None


class RiskFinding(AgentFinding):
    """Output from the investment risk branch."""

    agent: str = "risk"
    risks: list[RiskItem] = Field(default_factory=list, max_length=MAX_RISKS)
    limitations: list[str] = Field(default_factory=list, exclude_if=lambda value: not value)
    retrieval: RetrievalReport | None = Field(default=None, exclude_if=lambda value: value is None)


class ReviewFinding(AgentFinding):
    """Reviewer output. The scaffold's sources field contains agent names."""

    agent: str = "reviewer"
    sources: list[str] = Field(default_factory=list)


class DecisionFinding(AgentFinding):
    """Final workflow output. The scaffold currently leaves the outcome undecided."""

    agent: str = "decision"
    outcome: str = "undecided"
