"""Check running policy/intake workers using real Camunda process instances.

Requires Camunda, backend, MCP, both workers and model access. Deploys the
updated DMN and two small test processes; leaves completed instances in Operate.
"""

import asyncio
import json
from pathlib import Path
import sys
import tempfile

from pyzeebe import ZeebeClient, create_insecure_channel


ROOT = Path(__file__).resolve().parents[1]
INTAKE_PROCESS = "Process_0nqzvo3"
POLICY_PROCESS = "ais9-policy-worker-test"


async def run(client, process, variables):
    result = await asyncio.wait_for(client.run_process_with_result(
        process, variables=variables, timeout=120_000,
    ), timeout=125)
    print(f"Completed {process}: instance {result.process_instance_key}", flush=True)
    return result.variables


async def verify(address):
    channel = create_insecure_channel(grpc_address=address)
    client = ZeebeClient(channel)
    try:
        intake_model = ROOT / "camunda/tests/intake-test.bpmn"
        # Reuse the single-task model for an isolated policy-worker check.
        policy_model = intake_model.read_text(encoding="utf-8").replace(
            INTAKE_PROCESS, POLICY_PROCESS,
        ).replace("intake-agent", "verify-policy").replace("Intake Agent", "Verify Policy")
        with tempfile.TemporaryDirectory(prefix="ais9-worker-check-") as directory:
            policy_path = Path(directory) / "policy-worker-test.bpmn"
            policy_path.write_text(policy_model, encoding="utf-8")
            await client.deploy_resource(
                ROOT / "camunda/claim-decision.dmn", intake_model, policy_path,
            )

        for policy_id, active, exists, reason in [
            ("POL001", True, True, "valid"),
            ("POL006", False, True, "expired"),
            ("UNKNOWN", False, False, "policy_not_found"),
        ]:
            result = await run(client, POLICY_PROCESS, {
                "policy_id": policy_id, "incident_date": "2026-11-20",
            })
            assert result["policy_active"] is active, result
            assert result["policy_exists"] is exists, result
            assert result["policy_reason"] == reason, result
            print(f"PASS: policy worker, {policy_id} -> {reason}", flush=True)

        claims = {claim["claim_id"]: claim for claim in json.loads(
            (ROOT / "data/sample_claims.json").read_text(encoding="utf-8")
        )}
        cases = [claims["C002"], claims["C007"], {
            "claim_id": "ambiguous", "policy_id": "POL001",
            "incident_description": "My car is damaged. I do not know when or how it happened. The cause and date are unclear.",
            "expected": {
                "covered": False, "relevant_articles": [],
                "review_reasons": ["unclear_incident_date", "unclear_incident_cause"],
            },
        }]
        for claim in cases:
            text = claim["incident_description"]
            if claim.get("incident_date"):
                text = f"Incident date: {claim['incident_date']}. {text}"
            result = await run(client, INTAKE_PROCESS, {
                "claim_id": f"worker-{claim['claim_id']}",
                "policy_id": claim["policy_id"], "incident_text": text,
            })
            expected = claim["expected"]
            assert result.get("error") is None, result
            assert result["covered"] is expected["covered"], result
            needs_review = result["intake_needs_review"]
            assert needs_review is bool(result["review_reasons"]), result
            assert 0 <= result["confidence"] <= 1, result
            citations = {f"Article {number}" for number in expected["relevant_articles"]}
            assert citations.issubset(set(result["cited_articles"])), result
            assert set(expected.get("review_reasons", [])).issubset(result["review_reasons"]), result

            decision = await client.evaluate_decision(
                decision_key=None, decision_id="claim-decision", variables={
                    **result, "needs_human_review": needs_review,
                    "total_eur": claim.get("repair_estimate_eur", 1000), "risk_level": "LOW",
                },
            )
            expected_decision = (
                "ESCALATE_ADJUSTER" if needs_review or result["confidence"] < 0.85
                else "AUTO_APPROVE" if result["covered"] else "AUTO_REJECT"
            )
            assert not decision.failure_message, decision.failure_message
            assert decision.decision_output == expected_decision, decision.decision_output
            print(f"PASS: intake worker + DMN, {claim['claim_id']} -> {decision.decision_output}", flush=True)
    finally:
        await channel.close()
    print("PASS: 3 policy-worker and 3 intake-worker/DMN checks")


if __name__ == "__main__":
    asyncio.run(verify(sys.argv[1] if len(sys.argv) > 1 else "localhost:26500"))
