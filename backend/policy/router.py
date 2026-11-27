from datetime import date

from fastapi import APIRouter, Depends, HTTPException
from psycopg import Connection

from backend.db import get_connection
from backend.policy.models import Policy, ValidationRequest, ValidationResult

router = APIRouter(prefix="/policies", tags=["policy"])


def find_policy(connection: Connection, policy_id: str):
    return connection.execute(
        "SELECT policy_id, coverage_type, valid_from, valid_to, deductible_eur "
        "FROM policy.policies WHERE policy_id = %s",
        (policy_id,),
    ).fetchone()


@router.get("/{policy_id}", response_model=Policy, responses={404: {}, 503: {}})
def get_policy(policy_id: str, connection: Connection = Depends(get_connection)):
    """Metadata for MCP; status describes today, not a historical incident."""
    policy = find_policy(connection, policy_id)
    if policy is None:
        raise HTTPException(status_code=404, detail="Policy not found")
    today = date.today()
    if today < policy["valid_from"]:
        status = "not_yet_active"
    elif today > policy["valid_to"]:
        status = "expired"
    else:
        status = "active"
    return Policy(**policy, status=status)


@router.post(
    "/{policy_id}/validate", response_model=ValidationResult, responses={503: {}}
)
def validate_policy(
    policy_id: str,
    request: ValidationRequest,
    connection: Connection = Depends(get_connection),
):
    """Check existence and inclusive validity dates; no coverage or payout decision."""
    policy = find_policy(connection, policy_id)
    if policy is None:
        reason = "policy_not_found"
    elif request.incident_date < policy["valid_from"]:
        reason = "not_yet_valid"
    elif request.incident_date > policy["valid_to"]:
        reason = "expired"
    else:
        reason = "valid"
    return ValidationResult(
        policy_id=policy_id,
        incident_date=request.incident_date,
        exists=policy is not None,
        policy_active=reason == "valid",
        reason=reason,
    )
