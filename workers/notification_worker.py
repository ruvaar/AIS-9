import os
from urllib.parse import quote

import httpx
from pyzeebe import ZeebeWorker


def register(worker: ZeebeWorker) -> None:
    backend_url = os.getenv("BACKEND_URL", "http://localhost:8001").rstrip("/")

    @worker.task(task_type="send-notification", timeout_ms=30_000)
    async def send_notification(
        claim_id: str, decision: str, total_eur: float | None = None, recipient: str | None = None,
    ) -> dict:
        if decision == "ESCALATE_ADJUSTER":
            raise ValueError("A final decision is required")
        async with httpx.AsyncClient(timeout=10.0) as client:
            response = await client.patch(
                f"{backend_url}/claims/{quote(claim_id, safe='')}/decision",
                json={"status": "CLOSED", "decision": decision, "total_eur": total_eur},
            )
            response.raise_for_status()
            response = await client.post(f"{backend_url}/notifications/send", json={
                "claim_id": claim_id,
                "decision": decision,
                "message": f"Claim {claim_id}: {decision}",
                "recipient": recipient,
            })
            response.raise_for_status()
        return {"notification_id": response.json()["notification_id"]}
