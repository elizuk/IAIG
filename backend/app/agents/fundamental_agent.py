"""Fundamental agent.

Responsibility: assess a company's financial statements and filings.
This module does not call external services or persist data.
"""

from app.models.schemas import AnalysisRequest, FundamentalFinding


class FundamentalAgent:
    """Placeholder for fundamental analysis."""

    def run(self, request: AnalysisRequest) -> FundamentalFinding:
        return FundamentalFinding(
            subject=request.subject,
            summary="Fundamental analysis is not implemented yet.",
        )
