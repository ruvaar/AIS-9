from datetime import date
from typing import Literal, TypedDict

from pydantic import BaseModel, ConfigDict, Field

from mcp_server.schemas import (
    ClaimHistoryResult,
    DuplicateCheckResult,
)


RiskLevel = Literal["LOW", "MED", "HIGH"]


class RiskDecision(BaseModel):
    model_config = ConfigDict(extra="forbid")

    risk_level: RiskLevel
    flags: list[str]
    rationale: str = Field(min_length=1)


class RiskResult(RiskDecision):
    needs_human_review: bool
    error: str | None = None


class RiskState(TypedDict, total=False):
    claim_id: str
    policy_id: str
    estimate_hash: str
    incident_date: date

    history: ClaimHistoryResult
    duplicate: DuplicateCheckResult

    decision: RiskDecision
    result: RiskResult

    tool_calls: int
    input_tokens: int
    output_tokens: int

    error: str | None
