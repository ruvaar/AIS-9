"""Evaluate the deployed claim-decision DMN through the same gateway as the workers.

Run after deploying camunda/claim-decision.dmn:
    python scripts/verify_decision.py [localhost:26500]
"""

import asyncio
import sys

from pyzeebe import ZeebeClient, create_insecure_channel


def decision_cases():
    base = {
        "covered": True, "total_eur": 1000, "risk_level": "LOW",
        "confidence": 0.99, "needs_human_review": False,
    }
    cases = [
        ("review overrides approval", {"needs_human_review": True}, "ESCALATE_ADJUSTER"),
        ("review overrides rejection", {"covered": False, "needs_human_review": True}, "ESCALATE_ADJUSTER"),
        ("review at approval boundaries", {"total_eur": 2000, "confidence": 0.85, "needs_human_review": True}, "ESCALATE_ADJUSTER"),
        ("automatic approval", {}, "AUTO_APPROVE"),
        ("approval at boundaries", {"total_eur": 2000, "confidence": 0.85}, "AUTO_APPROVE"),
        ("automatic rejection", {"covered": False}, "AUTO_REJECT"),
        ("large repair", {"total_eur": 2000.01}, "ESCALATE_ADJUSTER"),
        ("medium risk", {"risk_level": "MED"}, "ESCALATE_ADJUSTER"),
        ("high risk", {"risk_level": "HIGH"}, "ESCALATE_ADJUSTER"),
        ("low confidence approval", {"confidence": 0.84}, "ESCALATE_ADJUSTER"),
        ("low confidence rejection", {"covered": False, "confidence": 0.84}, "ESCALATE_ADJUSTER"),
        ("null review flag", {"needs_human_review": None}, "ESCALATE_ADJUSTER"),
        ("string review flag", {"needs_human_review": "false"}, "ESCALATE_ADJUSTER"),
        ("numeric review flag", {"needs_human_review": 0}, "ESCALATE_ADJUSTER"),
        ("unknown risk", {"risk_level": "UNKNOWN"}, "ESCALATE_ADJUSTER"),
    ]
    result = [(name, {**base, **changes}, expected) for name, changes, expected in cases]
    missing = {key: value for key, value in base.items() if key != "needs_human_review"}
    result.append(("missing review flag", missing, "ESCALATE_ADJUSTER"))
    return result


async def verify(address):
    channel = create_insecure_channel(grpc_address=address)
    client = ZeebeClient(channel)
    try:
        for name, variables, expected in decision_cases():
            result = await asyncio.wait_for(client.evaluate_decision(
                decision_key=None, decision_id="claim-decision", variables=variables,
            ), timeout=15)
            assert not result.failure_message, f"{name}: {result.failure_message}"
            assert result.decision_output == expected, f"{name}: expected {expected}, got {result.decision_output}"
            print(f"PASS: {name} -> {expected}")
    finally:
        await channel.close()
    print(f"PASS: {len(decision_cases())} deployed DMN checks")


if __name__ == "__main__":
    asyncio.run(verify(sys.argv[1] if len(sys.argv) > 1 else "localhost:26500"))
