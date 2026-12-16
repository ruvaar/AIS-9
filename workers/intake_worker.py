import asyncio
import os

from pyzeebe import ZeebeWorker, create_insecure_channel
from agents.intake_agent.agent import run_intake_agent


def register(worker: ZeebeWorker) -> None:
    @worker.task(task_type="intake-agent", timeout_ms=120_000)
    async def intake_agent(
        claim_id: str,
        policy_id: str,
        incident_text: str,
        incident_date: str | None = None,
    ) -> dict:

        print(f"Analyzing claim: {claim_id}")

        result = await asyncio.to_thread(
            run_intake_agent,
            claim_id,
            policy_id,
            incident_text,
            incident_date=incident_date,
        )

        print(f"Intake Agent result: {result}")

        result["intake_needs_review"] = result.pop("needs_human_review")
        return result


async def main():
    channel = create_insecure_channel(grpc_address=os.getenv("ZEEBE_ADDRESS", "localhost:26500"))
    worker = ZeebeWorker(channel)
    register(worker)
    print("Intake worker started.")
    print("Waiting for intake-agent jobs...")

    await worker.work()


if __name__ == "__main__":
    asyncio.run(main())
