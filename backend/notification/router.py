from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from psycopg import Connection
from psycopg.errors import ForeignKeyViolation
from pydantic import BaseModel, Field

from backend.db import get_connection

router = APIRouter(prefix="/notifications", tags=["notifications"])


class NotificationRequest(BaseModel):
    claim_id: str = Field(min_length=1)
    decision: str = Field(min_length=1)
    message: str = Field(min_length=1)
    recipient: str | None = None


class Notification(NotificationRequest):
    notification_id: int
    created_at: datetime


@router.post("/send", status_code=201, response_model=Notification)
def send_notification(request: NotificationRequest, connection: Connection = Depends(get_connection)):
    try:
        record = connection.execute(
            """
            INSERT INTO notification.notifications (claim_id, decision, message, recipient)
            VALUES (%s, %s, %s, %s)
            RETURNING *
            """,
            (request.claim_id, request.decision, request.message, request.recipient),
        ).fetchone()
    except ForeignKeyViolation as exc:
        raise HTTPException(status_code=404, detail="Claim not found") from exc
    return Notification(**record)
