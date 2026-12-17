import asyncio
from datetime import date
import os
from typing import Annotated
from uuid import uuid4

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from psycopg import Connection
from pyzeebe import ZeebeClient, create_insecure_channel
from pyzeebe.errors import PyZeebeError

from backend.db import get_connection
from backend.documents.router import read_pdf_upload
from backend.documents.service import document_transaction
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


@router.post("/submit", status_code=201)
def submit_claim(
    policy_id: Annotated[str, Form(min_length=1, pattern=r"\S")],
    incident_date: Annotated[date, Form()],
    incident_text: Annotated[str, Form(min_length=1, pattern=r"\S")],
    file: Annotated[UploadFile, File()],
    connection: Annotated[Connection, Depends(get_connection)],
    claim_id: Annotated[str | None, Form(max_length=128, pattern=r"^[A-Za-z0-9_-]+$")] = None,
) -> dict[str, str]:
    claim_id = claim_id or f"CLM-{uuid4().hex[:12]}"
    try:
        filename, content = read_pdf_upload(claim_id, file)
        with document_transaction(connection, claim_id, filename, content) as document:
            claim = create_claim(ClaimCreate(
                claim_id=claim_id, policy_id=policy_id, incident_date=incident_date,
                incident_text=incident_text, estimate_hash=document.sha256_hash,
            ), connection)
    except OSError as exc:
        raise HTTPException(status_code=503, detail="Document storage unavailable") from exc

    variables = claim.model_dump(mode="json", include={
        "claim_id", "policy_id", "incident_date", "incident_text", "estimate_hash",
    })
    variables["document_id"] = document.document_id
    try:
        process_key = asyncio.run(start_claim_process(variables))
    except (PyZeebeError, TimeoutError) as exc:
        raise HTTPException(status_code=503, detail={
            "message": "Claim saved. Camunda did not confirm the workflow start.",
            "claim_id": claim_id,
        }) from exc
    return {
        "claim_id": claim_id, "document_id": document.document_id,
        "estimate_hash": document.sha256_hash, "process_instance_key": str(process_key),
    }


async def start_claim_process(variables: dict) -> int:
    channel = create_insecure_channel(grpc_address=os.getenv("ZEEBE_ADDRESS", "localhost:26500"))
    try:
        result = await asyncio.wait_for(
            ZeebeClient(channel).run_process("Process_0q2h1iz", variables=variables), timeout=10,
        )
        return result.process_instance_key
    finally:
        await channel.close()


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
