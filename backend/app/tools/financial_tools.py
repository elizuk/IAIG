"""Financial tools the model may call against one analysis context."""

import json
import logging
from typing import Literal

from pydantic import BaseModel, ValidationError

from app.models.schemas import AnalysisContext, FinancialIndicator

logger = logging.getLogger(__name__)

MAX_TOOL_CALLS = 3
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


class IndicatorQuery(BaseModel):
    """Validated arguments for ``get_financial_indicator``."""

    metric: IndicatorMetric


FINANCIAL_INDICATOR_TOOL = {
    "type": "function",
    "name": "get_financial_indicator",
    "description": (
        "Return one financial indicator already calculated for the current analysis. "
        "Do not invent a value when the indicator is missing or unavailable."
    ),
    "strict": True,
    "parameters": {
        "type": "object",
        "properties": {
            "metric": {
                "type": "string",
                "enum": [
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
                ],
            }
        },
        "required": ["metric"],
        "additionalProperties": False,
    },
}


def execute_financial_tool(context: AnalysisContext, name: str, arguments: str) -> str:
    """Validate tool arguments, then return the matching calculated indicator."""
    if name != "get_financial_indicator":
        logger.info("Financial tool rejected name=%s code=unknown_tool", name)
        return json.dumps({"error": "unknown_tool"})

    try:
        query = IndicatorQuery.model_validate_json(arguments)
    except ValidationError:
        logger.info("Financial tool rejected name=%s code=invalid_arguments", name)
        return json.dumps({"error": "invalid_arguments"})

    indicator = _find_indicator(context, query.metric)
    logger.info("Financial tool executed name=%s metric=%s", name, query.metric)
    if indicator is None:
        return json.dumps(
            {
                "metric": query.metric,
                "status": "unavailable",
                "reason": "The indicator is not present in this analysis context.",
            }
        )
    return indicator.model_dump_json()


def _find_indicator(context: AnalysisContext, metric: str) -> FinancialIndicator | None:
    candidates = [
        *context.performance,
        *context.financial_health,
        *context.cash_flow,
    ]
    if context.annual_pe is not None:
        candidates.append(context.annual_pe)
    for indicator in candidates:
        if indicator.metric == metric:
            return indicator
    return None
