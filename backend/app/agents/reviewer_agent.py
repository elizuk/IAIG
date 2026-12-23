"""Reviewer agent.

Responsibility: check the other agents' findings for consistency.
This module does not call external services or persist data.
"""

from app.models.schemas import AgentFinding, AnalysisRequest, ReviewFinding


class ReviewerAgent:
    """Placeholder that records which findings it would review."""

    def run(self, request: AnalysisRequest, findings: list[AgentFinding]) -> ReviewFinding:
        return ReviewFinding(
            subject=request.subject,
            summary="Review is not implemented yet.",
            sources=[finding.agent for finding in findings],
        )
