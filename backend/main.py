from pathlib import Path

import psycopg
from fastapi import Depends, FastAPI
from fastapi.responses import FileResponse, JSONResponse

from backend.claims.router import router as claims_router
from backend.db import get_connection
from backend.documents.router import router as documents_router
from backend.notification.router import router as notification_router
from backend.payment.router import router as payment_router
from backend.policy.router import router as policy_router

app = FastAPI(
    title="AIS Group 9 Claims Backend",
    version="0.1.0",
    description="Initial policy slice of the car insurance claims modular monolith.",
)

app.include_router(policy_router)
app.include_router(documents_router)
app.include_router(claims_router)
app.include_router(payment_router)
app.include_router(notification_router)


@app.get("/", include_in_schema=False)
def submission_page():
    return FileResponse(Path(__file__).resolve().parents[1] / "frontend/index.html", media_type="text/html")


@app.exception_handler(psycopg.Error)
async def database_unavailable(_request, _exception):
    # Do not expose connection strings or return fabricated policy data.
    return JSONResponse(status_code=503, content={"detail": "Database unavailable"})


@app.get("/health", tags=["health"], responses={503: {}})
def health(connection: psycopg.Connection = Depends(get_connection)):
    """Readiness check that makes a real database round trip."""
    connection.execute("SELECT 1").fetchone()
    return {"status": "ok", "database": "connected"}
