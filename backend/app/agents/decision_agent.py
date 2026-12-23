"""Decision agent.

Responsibility: turn a completed review into a recommendation.
This module does not call a model or persist a decision.
"""

from app.models.schemas import AnalysisRequest, DecisionFinding, ReviewFinding


class DecisionAgent:
    """Placeholder for the final recommendation."""

    def run(self, request: AnalysisRequest, review: ReviewFinding) -> DecisionFinding:
        return DecisionFinding(
            subject=review.subject or request.subject,
            summary="Decision is not implemented yet.",
            outcome="undecided",
        )
