from datetime import date
from typing import Literal

from pydantic import BaseModel, Field


class Policy(BaseModel):
    policy_id: str
    status: Literal["active", "expired", "not_yet_active"]
    coverage_type: Literal["CASCO", "LIABILITY"]
    valid_from: date
    valid_to: date
    deductible_eur: float = Field(ge=0, allow_inf_nan=False)


class ValidationRequest(BaseModel):
    incident_date: date = Field(description="Incident date in YYYY-MM-DD format")


class ValidationResult(BaseModel):
    policy_id: str
    incident_date: date
    exists: bool
    policy_active: bool
    reason: Literal["valid", "policy_not_found", "not_yet_valid", "expired"]
