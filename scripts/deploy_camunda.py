import asyncio
import os
from pathlib import Path
import sys

from pyzeebe import ZeebeClient, create_insecure_channel
from pyzeebe.errors import PyZeebeError


CAMUNDA_DIR = Path(__file__).resolve().parents[1] / "camunda"
RESOURCES = ("to-be.bpmn", "claim-decision.dmn", "claim-review.form")


async def deploy():
    address = os.getenv("ZEEBE_ADDRESS", "localhost:26500")
    channel = create_insecure_channel(grpc_address=address)
    try:
        response = await asyncio.wait_for(
            ZeebeClient(channel).deploy_resource(*(CAMUNDA_DIR / name for name in RESOURCES)), timeout=30,
        )
    finally:
        await channel.close()

    print(f"Deployment {response.key}")
    for resource in response.deployments:
        name = getattr(resource, "resource_name", None) or resource.dmn_decision_id
        print(f"  {name}  version {resource.version}")


if __name__ == "__main__":
    try:
        asyncio.run(deploy())
    except (OSError, PyZeebeError, TimeoutError) as exc:
        sys.exit(f"Camunda deployment failed: {exc or type(exc).__name__}")
