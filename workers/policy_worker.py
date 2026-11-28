import asyncio

import httpx
from pyzeebe import ZeebeWorker, create_insecure_channel


BACKEND_URL = "http://localhost:8001"
ZEEBE_ADDRESS = "localhost:26500"


async def main():
    channel = create_insecure_channel(
        grpc_address=ZEEBE_ADDRESS
    )

    worker = ZeebeWorker(channel)

    @worker.task(task_type="verify-policy")
    async def verify_policy(
        policy_id: str,
        incident_date: str
    ) -> dict:

        print(f"Validating policy: {policy_id}")

        async with httpx.AsyncClient(timeout=10.0) as client:
            response = await client.post(
                f"{BACKEND_URL}/policies/{policy_id}/validate",
                json={"incident_date": incident_date}
            )

            response.raise_for_status()

            result = response.json()

        if type(result["policy_active"]) is not bool:
            raise ValueError("Invalid policy validation response")

        print(f"Policy validation result: {result}")

        return {
            "policy_active": result["policy_active"],
            "policy_reason": result["reason"],
            "policy_exists": result["exists"]
        }

    print("Policy worker started.")
    print("Waiting for verify-policy jobs...")

    await worker.work()


if __name__ == "__main__":
    asyncio.run(main())