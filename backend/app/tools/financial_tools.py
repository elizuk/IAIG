"""Financial tools the model may call against one analysis context."""

import json
import logging

from pydantic import BaseModel, ValidationError

from app.models.schemas import AnalysisContext, IndicatorMetric

logger = logging.getLogger(__name__)

MAX_TOOL_CALLS = 3


class IndicatorQuery(BaseModel, extra="forbid"):
    """Validated arguments for ``get_financial_indicator``."""

    metric: IndicatorMetric


FINANCIAL_INDICATOR_TOOL = {
    "type": "function",
    "name": "get_financial_indicator",
    "description": (
        "Return the latest calculated indicator with its formula and full input evidence. "
        "Do not invent a value when the indicator is missing or unavailable."
    ),
    "strict": True,
    "parameters": IndicatorQuery.model_json_schema(),
}


def execute_financial_tool(context: AnalysisContext, name: str, arguments: str) -> str:
    """Validate tool arguments, then return the matching calculated indicator."""
    if name != FINANCIAL_INDICATOR_TOOL["name"]:
        logger.info("Financial tool rejected code=unknown_tool")
        return json.dumps({"error": "unknown_tool"})

    try:
        query = IndicatorQuery.model_validate_json(arguments)
    except ValidationError:
        logger.info("Financial tool rejected name=%s code=invalid_arguments", name)
        return json.dumps({"error": "invalid_arguments"})

    indicator = next((item for item in context.indicators() if item.metric == query.metric), None)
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
