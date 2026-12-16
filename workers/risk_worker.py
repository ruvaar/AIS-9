
import asyncio
import json
import logging
import os
import time

from pyzeebe import ZeebeWorker, create_insecure_channel

from agents.risk_agent.agent import run_risk_agent


logger = logging.getLogger(__name__)


def register(worker: ZeebeWorker) -> None:
    @worker.task(task_type="risk-agent", timeout_ms=120_000)
    async def risk_agent(
        claim_id: str,
        policy_id: str,
        estimate_hash: str | None = None,
        incident_date: str | None = None,
    ) -> dict:

        started_at = time.perf_counter()

        logger.info(
            "Assessing risk for claim: %s",
            claim_id,
        )

        result = await asyncio.to_thread(
            run_risk_agent,
            claim_id,
            policy_id,
            estimate_hash or "",
            incident_date=incident_date,
        )

        duration_ms = round(
            (time.perf_counter() - started_at) * 1000,
            2,
        )

        variables = {
            "risk_level": result["risk_level"],
            "risk_flags": result["flags"],
            "risk_rationale": result["rationale"],
            "risk_needs_review": result["needs_human_review"],
            "risk_error": result["error"],
        }

        trace = {
            "claim_id": claim_id,
            "worker": "risk-agent",
            "duration_ms": duration_ms,
            "risk_level": result["risk_level"],
            "needs_human_review": result[
                "needs_human_review"
            ],
            "error": result["error"],
        }

        logger.info(
            "risk_worker_result %s",
            json.dumps(trace),
        )

        return variables


async def main():
    channel = create_insecure_channel(grpc_address=os.getenv("ZEEBE_ADDRESS", "localhost:26500"))
    worker = ZeebeWorker(channel)
    register(worker)
    logger.info("Risk worker started.")
    logger.info("Waiting for risk-agent jobs...")

    await worker.work()


if __name__ == "__main__":

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
    )

    asyncio.run(main())
