from datetime import date, datetime

from pydantic import BaseModel, Field


class ClaimCreate(BaseModel):
    claim_id: str = Field(min_length=1)
    policy_id: str = Field(min_length=1)
    incident_date: date
    incident_text: str = Field(min_length=1)
    estimate_hash: str | None = Field(
        default=None,
        pattern=r"^[a-fA-F0-9]{64}$"
    )
    total_eur: float | None = Field(
        default=None,
        ge=0,
        allow_inf_nan=False
    )


class Claim(ClaimCreate):
    status: str
    decision: str | None = None
    created_at: datetime


class ClaimDecisionUpdate(BaseModel):
    status: str = Field(min_length=1)
    decision: str = Field(min_length=1)
    total_eur: float | None = Field(default=None, ge=0, allow_inf_nan=False)


class ClaimHistory(BaseModel):
    policy_id: str
    claims: list[Claim]
    count_last_6_months: int = Field(ge=0)
    count_last_12_months: int = Field(ge=0)


class DuplicateCheckResult(BaseModel):
    is_duplicate: bool
    matching_claim_ids: list[str]
