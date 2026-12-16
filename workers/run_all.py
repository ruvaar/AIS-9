import asyncio
import logging
import os

from pyzeebe import ZeebeWorker, create_insecure_channel

from workers import assessment_worker, intake_worker, notification_worker, payout_worker, policy_worker, risk_worker


async def main():
    channel = create_insecure_channel(grpc_address=os.getenv("ZEEBE_ADDRESS", "localhost:26500"))
    try:
        worker = ZeebeWorker(channel)
        for module in (policy_worker, intake_worker, assessment_worker, risk_worker, payout_worker, notification_worker):
            module.register(worker)
        logging.info("Starting six claims workers")
        await worker.work()
    finally:
        await channel.close()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    asyncio.run(main())
