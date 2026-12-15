from datetime import date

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
