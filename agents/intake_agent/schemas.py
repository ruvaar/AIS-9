from typing import TypedDict

from pydantic import BaseModel, Field


class IntakeDecision(BaseModel):
    covered: bool
    cited_articles: list[str]
    confidence: float = Field(
        ge=0, le=1, allow_inf_nan=False,
        description="Confidence in a final coverage decision based on sufficient incident evidence. "
                    "Must be below 0.85 when the incident date or cause is missing or unclear.",
    )
    summary: str = Field(min_length=1)


class IntakeResult(IntakeDecision):
    needs_human_review: bool
    error: str | None = None


class IntakeState(TypedDict, total=False):
    claim_id: str
    policy_id: str
    incident_text: str
    policy: dict
    clauses: list[dict]
    decision: IntakeDecision
    had_error: bool
    error: str | None
    result: IntakeResult
