from datetime import datetime
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, Response
from psycopg import Connection
from psycopg.errors import ForeignKeyViolation
from pydantic import BaseModel, Field

from backend.db import get_connection

router = APIRouter(prefix="/payments", tags=["payments"])


class PayoutRequest(BaseModel):
    claim_id: str = Field(min_length=1)
    amount_eur: Decimal = Field(gt=0, max_digits=10, decimal_places=2)
    idempotency_key: str = Field(min_length=1)


class Payout(PayoutRequest):
    payout_id: int
    amount_eur: float
    created_at: datetime


@router.post("/execute", status_code=201, response_model=Payout, responses={200: {"model": Payout}})
def execute_payout(
    request: PayoutRequest,
    response: Response,
    connection: Connection = Depends(get_connection),
):
    try:
        payout = connection.execute(
            """
            INSERT INTO payment.payouts (claim_id, amount_eur, idempotency_key)
            VALUES (%s, %s, %s)
            ON CONFLICT (idempotency_key) DO NOTHING
            RETURNING *
            """,
            (request.claim_id, request.amount_eur, request.idempotency_key),
        ).fetchone()
    except ForeignKeyViolation as exc:
        raise HTTPException(status_code=404, detail="Claim not found") from exc

    if payout is None:
        payout = connection.execute(
            "SELECT * FROM payment.payouts WHERE idempotency_key = %s",
            (request.idempotency_key,),
        ).fetchone()
        response.status_code = 200
    return Payout(**payout)
