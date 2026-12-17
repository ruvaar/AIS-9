import os

import httpx
from pyzeebe import ZeebeWorker


def register(worker: ZeebeWorker) -> None:
    backend_url = os.getenv("BACKEND_URL", "http://localhost:8001").rstrip("/")

    @worker.task(task_type="execute-payout", timeout_ms=30_000)
    async def execute_payout(claim_id: str, total_eur: float) -> dict:
        async with httpx.AsyncClient(timeout=10.0) as client:
            response = await client.post(f"{backend_url}/payments/execute", json={
                "claim_id": claim_id,
                "amount_eur": total_eur,
                "idempotency_key": f"payout-{claim_id}",
            })
            response.raise_for_status()
        return {"payout_id": response.json()["payout_id"]}
