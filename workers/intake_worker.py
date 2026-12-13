import asyncio

from pyzeebe import ZeebeWorker, create_insecure_channel
from agents.intake_agent.agent import run_intake_agent


ZEEBE_ADDRESS = "localhost:26500"


async def main():
    channel = create_insecure_channel(
        grpc_address=ZEEBE_ADDRESS
    )

    worker = ZeebeWorker(channel)

    @worker.task(task_type="intake-agent")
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

        return result

    print("Intake worker started.")
    print("Waiting for intake-agent jobs...")

    await worker.work()


if __name__ == "__main__":
    asyncio.run(main())
