import asyncio
from datetime import date, datetime, timezone
from decimal import Decimal
from unittest.mock import AsyncMock, Mock, call

import httpx
import pytest
from fastapi.testclient import TestClient
from pyzeebe import ZeebeTaskRouter

from backend.db import get_connection
from backend.main import app
from mcp_server.server import mcp
from workers import notification_worker, payout_worker, run_all


@pytest.fixture
def api():
    connection = Mock()
    app.dependency_overrides[get_connection] = lambda: connection
    try:
        with TestClient(app) as client:
            yield client, connection
    finally:
        app.dependency_overrides.pop(get_connection)


def test_payout_replay_returns_original_record(api):
    client, connection = api
    payload = {"claim_id": "TEST001", "amount_eur": 450.25, "idempotency_key": "payout-TEST001"}
    record = {**payload, "payout_id": 1, "created_at": datetime.now(timezone.utc)}
    connection.execute.return_value.fetchone.side_effect = [record, None, record]

    first = client.post("/payments/execute", json=payload)
    second = client.post("/payments/execute", json=payload)

    assert first.status_code == 201 and second.status_code == 200
    assert first.json() == second.json()
    assert first.json()["amount_eur"] == 450.25
    insert, replay, lookup = connection.execute.call_args_list
    assert insert == replay
    assert "ON CONFLICT (idempotency_key) DO NOTHING" in insert.args[0]
    assert insert.args[1] == ("TEST001", Decimal("450.25"), "payout-TEST001")
    assert lookup.args[1] == ("payout-TEST001",)


@pytest.mark.parametrize("recipient", [None, "customer@example.com"])
def test_send_notification_stores_and_returns_record(api, recipient):
    client, connection = api
    payload = {"claim_id": "TEST001", "decision": "AUTO_APPROVE", "message": "Your claim was approved."}
    record = {**payload, "recipient": recipient, "notification_id": 1,
              "created_at": datetime.now(timezone.utc)}
    connection.execute.return_value.fetchone.return_value = record
    if recipient is not None:
        payload["recipient"] = recipient

    response = client.post("/notifications/send", json=payload)

    assert response.status_code == 201
    assert response.json()["notification_id"] == 1
    assert response.json()["recipient"] == recipient
    assert response.json()["message"] == record["message"]
    sql, params = connection.execute.call_args.args
    assert "INSERT INTO notification.notifications" in sql
    assert params == ("TEST001", "AUTO_APPROVE", "Your claim was approved.", recipient)


def test_mcp_stays_read_only():
    tools = asyncio.run(mcp.list_tools())
    assert all(tool.annotations.readOnlyHint for tool in tools)
    assert {tool.name for tool in tools}.isdisjoint({"execute_payout", "execute_payment", "send_notification"})


def test_decision_patch_accepts_assessed_total(api):
    client, connection = api
    connection.execute.return_value.fetchone.return_value = {
        "claim_id": "TEST001", "policy_id": "POL001", "incident_date": date(2026, 12, 10),
        "incident_text": "Collision.", "decision": "AUTO_APPROVE", "status": "CLOSED",
        "total_eur": 450.25, "created_at": datetime.now(timezone.utc),
    }

    response = client.patch("/claims/TEST001/decision", json={
        "status": "CLOSED", "decision": "AUTO_APPROVE", "total_eur": 450.25,
    })

    assert response.status_code == 200 and response.json()["total_eur"] == 450.25
    assert connection.execute.call_args.args[1] == ("CLOSED", "AUTO_APPROVE", 450.25, "TEST001")


def test_workers_execute_payout_and_save_decision_before_notification(monkeypatch):
    tasks = []
    worker = Mock()
    worker.task.return_value = tasks.append
    client = AsyncMock()
    client.__aenter__.return_value = client
    client.patch.return_value = Mock()
    client.post.side_effect = [Mock(json=Mock(return_value={"payout_id": 1})),
                               Mock(json=Mock(return_value={"notification_id": 2}))]
    monkeypatch.setenv("BACKEND_URL", "http://backend:8001")
    monkeypatch.setattr(httpx, "AsyncClient", Mock(return_value=client))
    payout_worker.register(worker)
    notification_worker.register(worker)

    assert asyncio.run(tasks[0]("TEST001", 450.25)) == {"payout_id": 1}
    assert asyncio.run(tasks[1]("TEST001", "AUTO_APPROVE", 450.25)) == {"notification_id": 2}

    assert [request for request in client.mock_calls if request[0] in {"patch", "post"}] == [
        call.post("http://backend:8001/payments/execute", json={
            "claim_id": "TEST001", "amount_eur": 450.25, "idempotency_key": "payout-TEST001",
        }),
        call.patch("http://backend:8001/claims/TEST001/decision", json={
            "status": "CLOSED", "decision": "AUTO_APPROVE", "total_eur": 450.25,
        }),
        call.post("http://backend:8001/notifications/send", json={
            "claim_id": "TEST001", "decision": "AUTO_APPROVE", "message": "Claim TEST001: AUTO_APPROVE",
            "recipient": None,
        }),
    ]


def test_run_all_registers_six_tasks_on_one_worker(monkeypatch):
    router = ZeebeTaskRouter()
    router.work = AsyncMock()
    channel = Mock(close=AsyncMock())
    create_channel = Mock(return_value=channel)
    create_worker = Mock(return_value=router)
    monkeypatch.setenv("ZEEBE_ADDRESS", "zeebe:26500")
    monkeypatch.setattr(run_all, "create_insecure_channel", create_channel)
    monkeypatch.setattr(run_all, "ZeebeWorker", create_worker)

    asyncio.run(run_all.main())

    assert {task.type for task in router.tasks} == {
        "verify-policy", "intake-agent", "assessment-agent", "risk-agent", "execute-payout", "send-notification",
    }
    create_channel.assert_called_once_with(grpc_address="zeebe:26500")
    create_worker.assert_called_once_with(channel)
    router.work.assert_awaited_once()
    channel.close.assert_awaited_once()
