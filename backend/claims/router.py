from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query
from psycopg import Connection

from backend.db import get_connection
from backend.claims.models import (
    Claim,
    ClaimCreate,
    ClaimDecisionUpdate,
    ClaimHistory,
    DuplicateCheckResult,
)

router = APIRouter(prefix="/claims", tags=["claims"])


# 1. Create a new claim
@router.post("", response_model=Claim, status_code=201)
def create_claim(
    request: ClaimCreate,
    connection: Connection = Depends(get_connection),
):
    policy = connection.execute(
        "SELECT policy_id FROM policy.policies WHERE policy_id = %s",
        (request.policy_id,),
    ).fetchone()

    if policy is None:
        raise HTTPException(
            status_code=404, detail="Policy not found"
        )

    claim = connection.execute(
        """
        INSERT INTO claims.claims (
            claim_id,
            policy_id,
            incident_date,
            incident_text,
            estimate_hash,
            total_eur
        )
        VALUES (%s, %s, %s, %s, %s, %s)
        ON CONFLICT (claim_id) DO NOTHING
        RETURNING *
        """,
        (
            request.claim_id,
            request.policy_id,
            request.incident_date,
            request.incident_text,
            request.estimate_hash.lower()
            if request.estimate_hash else None,
            request.total_eur,
        ),
    ).fetchone()

    if claim is None:
        raise HTTPException(
            status_code=409, detail="Claim already exists"
        )

    return Claim(**claim)


# 2. Get claim history
@router.get(
    "/history/{policy_id}",
    response_model=ClaimHistory,
)
def get_claim_history(
    policy_id: str,
    exclude_claim_id: str | None = None,
    connection: Connection = Depends(get_connection),
    incident_date: date | None = None,
):
    policy = connection.execute(
        "SELECT policy_id FROM policy.policies WHERE policy_id = %s",
        (policy_id,),
    ).fetchone()

    if policy is None:
        raise HTTPException(
            status_code=404, detail="Policy not found"
        )

    claims = connection.execute(
        """
        SELECT *
        FROM claims.claims
        WHERE policy_id = %s
          AND claim_id IS DISTINCT FROM %s
          AND (%s::date IS NULL OR incident_date < %s::date)
        ORDER BY created_at DESC
        """,
        (policy_id, exclude_claim_id, incident_date, incident_date),
    ).fetchall()

    counts = connection.execute(
        """
        WITH anchor AS (SELECT %s::date AS reference_date)
        SELECT
            COUNT(*) FILTER (
                WHERE CASE WHEN reference_date IS NULL
                    THEN created_at BETWEEN NOW() - INTERVAL '6 months' AND NOW()
                    ELSE incident_date >= reference_date - INTERVAL '6 months'
                         AND incident_date < reference_date
                END
            ) AS count_last_6_months,
            COUNT(*) FILTER (
                WHERE CASE WHEN reference_date IS NULL
                    THEN created_at BETWEEN NOW() - INTERVAL '12 months' AND NOW()
                    ELSE incident_date >= reference_date - INTERVAL '12 months'
                         AND incident_date < reference_date
                END
            ) AS count_last_12_months
        FROM claims.claims CROSS JOIN anchor
        WHERE policy_id = %s
          AND claim_id IS DISTINCT FROM %s
        """,
        (incident_date, policy_id, exclude_claim_id),
    ).fetchone()

    return ClaimHistory(
        policy_id=policy_id,
        claims=[Claim(**claim) for claim in claims],
        count_last_6_months=counts["count_last_6_months"],
        count_last_12_months=counts["count_last_12_months"],
    )


# 3. Check for duplicate repair estimates
@router.get(
    "/duplicate-check",
    response_model=DuplicateCheckResult,
)
def check_duplicate_estimate(
    estimate_hash: str = Query(
        pattern=r"^[a-fA-F0-9]{64}$"
    ),
    exclude_claim_id: str = Query(min_length=1),
    connection: Connection = Depends(get_connection),
):
    matches = connection.execute(
        """
        SELECT claim_id
        FROM claims.claims
        WHERE estimate_hash = %s
          AND claim_id != %s
        ORDER BY claim_id
        """,
        (estimate_hash.lower(), exclude_claim_id),
    ).fetchall()

    matching_ids = [
        match["claim_id"] for match in matches
    ]

    return DuplicateCheckResult(
        is_duplicate=bool(matching_ids),
        matching_claim_ids=matching_ids,
    )


# 4. Get a single claim
@router.get("/{claim_id}", response_model=Claim)
def get_claim(
    claim_id: str,
    connection: Connection = Depends(get_connection),
):
    claim = connection.execute(
        """
        SELECT *
        FROM claims.claims
        WHERE claim_id = %s
        """,
        (claim_id,),
    ).fetchone()

    if claim is None:
        raise HTTPException(
            status_code=404, detail="Claim not found"
        )

    return Claim(**claim)


# 5. Update the final claim decision
@router.patch(
    "/{claim_id}/decision",
    response_model=Claim,
)
def update_claim_decision(
    claim_id: str,
    request: ClaimDecisionUpdate,
    connection: Connection = Depends(get_connection),
):
    claim = connection.execute(
        """
        UPDATE claims.claims
        SET status = %s,
            decision = %s,
            total_eur = COALESCE(%s, total_eur)
        WHERE claim_id = %s
        RETURNING *
        """,
        (
            request.status,
            request.decision,
            request.total_eur,
            claim_id,
        ),
    ).fetchone()

    if claim is None:
        raise HTTPException(
            status_code=404, detail="Claim not found"
        )

    return Claim(**claim)
