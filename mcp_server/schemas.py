from datetime import date, datetime

from pydantic import BaseModel, Field

from backend.documents.schemas import DocumentText


class PolicyDetails(BaseModel):
    found: bool
    policy_id: str
    status: str | None = None
    coverage_type: str | None = None
    valid_from: date | None = None
    valid_to: date | None = None
    deductible_eur: float | None = Field(default=None, ge=0, allow_inf_nan=False)


class PolicyClause(BaseModel):
    article: str
    clause_id: str
    text: str
    score: float = Field(ge=-1, le=1, allow_inf_nan=False)


class PolicyTermsSearchResult(BaseModel):
    matches: list[PolicyClause]


class EstimateTextResult(DocumentText):
    retryable: bool = False


class ClaimHistoryItem(BaseModel):
    claim_id: str
    policy_id: str
    incident_date: date
    incident_text: str
    estimate_hash: str | None = None
    total_eur: float | None = Field(
        default=None,
        ge=0,
        allow_inf_nan=False,
    )
    status: str
    decision: str | None = None
    created_at: datetime


class ClaimHistoryResult(BaseModel):
    policy_id: str
    claims: list[ClaimHistoryItem]
    count_last_6_months: int = Field(ge=0)
    count_last_12_months: int = Field(ge=0)


class DuplicateCheckResult(BaseModel):
    is_duplicate: bool
    matching_claim_ids: list[str]
