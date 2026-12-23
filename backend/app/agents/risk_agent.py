"""Risk agent.

Responsibility: identify downside scenarios and other material risks.
This module does not call external services or persist data.
"""

from app.models.schemas import AnalysisRequest, RiskFinding


class RiskAgent:
    """Placeholder for risk analysis."""

    def run(self, request: AnalysisRequest) -> RiskFinding:
        return RiskFinding(
            subject=request.subject,
            summary="Risk analysis is not implemented yet.",
        )
