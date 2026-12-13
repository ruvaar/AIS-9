from typing import TypedDict

from pydantic import BaseModel, Field


class _CoverageDecision(BaseModel):
    covered: bool
    cited_articles: list[str]
    confidence: float = Field(
        ge=0, le=1, allow_inf_nan=False,
        description="Self-reported confidence in the coverage decision.",
    )
    summary: str = Field(min_length=1)


class IntakeDecision(_CoverageDecision):
    incident_date_clear: bool = Field(
        description="Whether the incident text provides a clear date for the incident.",
    )
    incident_cause_clear: bool = Field(
        description="Whether the incident text clearly explains how the damage occurred.",
    )
    sufficient_policy_evidence: bool = Field(
        description="Whether the retrieved articles clearly establish coverage or exclusion.",
    )
    missing_information: list[str] = Field(
        description="Specific missing facts needed to decide coverage. Empty if none.",
    )


class IntakeResult(_CoverageDecision):
    needs_human_review: bool
    error: str | None = None
    review_reasons: list[str] = Field(default_factory=list)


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
