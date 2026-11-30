"""Market agent.

Responsibility: summarize price, volume, and broader market context.
This module does not select a market-data provider or call an API.
"""

from app.models.schemas import AnalysisRequest, MarketFinding


class MarketAgent:
    """Placeholder for market context."""

    def run(self, request: AnalysisRequest) -> MarketFinding:
        return MarketFinding(
            subject=request.subject,
            summary="Market analysis is not implemented yet.",
        )
