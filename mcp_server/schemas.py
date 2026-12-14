from datetime import date
from typing import Literal

from pydantic import BaseModel, Field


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


class RepairEstimateResult(BaseModel):
    claim_id: str
    document_id: str
    page_count: int = Field(default=0, ge=0)
    text: str = ""
    error: Literal[
        "DOCUMENT_UNAVAILABLE", "INVALID_CONTENT_TYPE", "UNREADABLE_PDF",
        "EMPTY_TEXT", "BACKEND_UNAVAILABLE", "BACKEND_ERROR",
    ] | None = None
    retryable: bool = False
