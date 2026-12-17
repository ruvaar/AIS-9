import asyncio
import json
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import httpx
import pytest

from scripts import deploy_camunda, verify_e2e


def test_deploy_sends_all_resources_together(monkeypatch, capsys):
    channel = Mock(close=AsyncMock())
    create_channel = Mock(return_value=channel)
    metadata = [SimpleNamespace(resource_name=name, version=index)
                for index, name in enumerate(deploy_camunda.RESOURCES, start=1)]
    deploy = AsyncMock(return_value=SimpleNamespace(key=123, deployments=metadata))
    monkeypatch.setenv("ZEEBE_ADDRESS", "zeebe:26500")
    monkeypatch.setattr(deploy_camunda, "create_insecure_channel", create_channel)
    monkeypatch.setattr(deploy_camunda, "ZeebeClient", Mock(return_value=Mock(deploy_resource=deploy)))

    asyncio.run(deploy_camunda.deploy())

    create_channel.assert_called_once_with(grpc_address="zeebe:26500")
    deploy.assert_awaited_once_with(*(deploy_camunda.CAMUNDA_DIR / name for name in deploy_camunda.RESOURCES))
    channel.close.assert_awaited_once()
    output = capsys.readouterr().out
    assert all(f"{item.resource_name}  version {item.version}" in output for item in metadata)


@pytest.mark.parametrize("scenario,decision", [("STP", "AUTO_APPROVE"), ("REJ", "AUTO_REJECT"), ("ESC", None)])
def test_verifier_checks_each_outcome(monkeypatch, tmp_path, digital_pdf, scenario, decision):
    claim_id = f"E2E-{scenario}-test"
    task_search = "http://camunda/v2/user-tasks/search"
    fixture = {"policy_id": "POL001", "incident_date": "2026-11-20",
               "incident_description": "Hit a barrier.", "repair_estimate_pdf": "estimate.pdf"}
    (tmp_path / "estimate.pdf").write_bytes(digital_pdf("Estimate total EUR 850"))
    monkeypatch.setattr(verify_e2e, "ROOT", tmp_path)
    payout = {"payout_id": 21, "idempotency_key": f"payout-{claim_id}", "amount_eur": Decimal("850.00")}
    db = Mock()
    db.execute.return_value.fetchall.return_value = [payout if scenario == "STP" else {"payout_id": None}]
    paths = []

    def handle(request):
        path = request.url.path
        paths.append(path)
        if path == "/claims/submit":
            assert request.method == "POST"
            assert claim_id.encode() in request.content
            assert (b"POL006" if scenario == "REJ" else b"POL001") in request.content
            assert b"%PDF-" in request.content
            return httpx.Response(201, json={"claim_id": claim_id, "process_instance_key": "123"})
        if path == f"/claims/{claim_id}":
            return httpx.Response(200, json={"status": "CLOSED" if decision else "PENDING", "decision": decision,
                                             "total_eur": 850 if scenario == "STP" else None})
        if path == "/v2/user-tasks/search":
            assert json.loads(request.content)["filter"] == {
                "processInstanceKey": "123", "elementId": verify_e2e.REVIEW_TASK, "state": "CREATED",
            }
            return httpx.Response(200, json={"items": [{"userTaskKey": "456"}]})
        assert path == "/payments/execute" and scenario == "STP"
        assert db.execute.call_count == 1
        assert json.loads(request.content) == {"claim_id": claim_id, "amount_eur": 850,
                                               "idempotency_key": payout["idempotency_key"]}
        return httpx.Response(200, json={"payout_id": payout["payout_id"]})

    with httpx.Client(base_url="http://backend", transport=httpx.MockTransport(handle)) as http:
        verify_e2e.verify_case(http, db, task_search, scenario, claim_id, fixture)

    assert ("/v2/user-tasks/search" in paths) == (scenario == "ESC")
    assert ("/payments/execute" in paths) == (scenario == "STP")
    assert db.execute.call_count == (2 if scenario == "STP" else 1)


def test_verifier_does_not_create_a_missing_payout(monkeypatch, tmp_path, digital_pdf):
    monkeypatch.setattr(verify_e2e, "ROOT", tmp_path)
    (tmp_path / "estimate.pdf").write_bytes(digital_pdf("Estimate"))
    fixture = {"policy_id": "POL001", "incident_date": "2026-11-20",
               "incident_description": "Hit a barrier.", "repair_estimate_pdf": "estimate.pdf"}
    http, db = Mock(), Mock()
    http.post.return_value.raise_for_status.return_value.json.return_value = {
        "claim_id": "E2E-STP-test", "process_instance_key": "123",
    }
    http.get.return_value.raise_for_status.return_value.json.return_value = {
        "status": "CLOSED", "decision": "AUTO_APPROVE", "total_eur": 850,
    }
    db.execute.return_value.fetchall.return_value = [{"payout_id": None}]

    with pytest.raises(RuntimeError, match="one existing payout"):
        verify_e2e.verify_case(http, db, "", "STP", "E2E-STP-test", fixture)

    assert http.post.call_count == 1
    assert http.post.call_args.args[0] == "/claims/submit"


def test_trace_check_requires_each_agent_for_the_current_claim(monkeypatch, tmp_path):
    path = tmp_path / "agent_runs.jsonl"
    monkeypatch.setattr(verify_e2e, "TRACE_PATH", path)
    records = [{"claim_id": "old-claim", "agent": "risk"},
               {"claim_id": "new-claim", "agent": "intake"}, {"claim_id": "new-claim", "agent": "assessment"}]
    path.write_text("\n".join(json.dumps(record) for record in records) + "\n", encoding="utf-8")
    with pytest.raises(RuntimeError, match="new-claim: risk"):
        verify_e2e.verify_traces(["new-claim"])

    with path.open("a", encoding="utf-8") as log:
        log.write(json.dumps({"claim_id": "new-claim", "agent": "risk"}) + "\n")
    verify_e2e.verify_traces(["new-claim"])
