import asyncio
from datetime import date, datetime, timezone
from hashlib import sha256
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, Mock

import pytest
from fastapi.testclient import TestClient
from pyzeebe.errors import ProcessDefinitionNotFoundError

from backend.claims import router as claims_router
from backend.db import get_connection
from backend.main import app
from mcp_server.server import mcp


CLAIM_FIELDS = {"policy_id": "POL001", "incident_date": "2026-11-20", "incident_text": "Hit a barrier."}


@pytest.fixture
def api(monkeypatch, tmp_path):
    connection = MagicMock()
    channel = Mock(close=AsyncMock())
    client = Mock(run_process=AsyncMock(return_value=SimpleNamespace(process_instance_key=9007199254740993)))
    monkeypatch.setenv("DOCUMENT_STORAGE_DIR", str(tmp_path))
    monkeypatch.setenv("ZEEBE_ADDRESS", "zeebe:26500")
    monkeypatch.setattr(claims_router, "create_insecure_channel", Mock(return_value=channel))
    monkeypatch.setattr(claims_router, "ZeebeClient", Mock(return_value=client))
    app.dependency_overrides[get_connection] = lambda: connection
    try:
        with TestClient(app) as http:
            yield http, connection, client.run_process, channel
    finally:
        app.dependency_overrides.pop(get_connection)


def claim_record(claim_id, digest):
    return {
        **CLAIM_FIELDS, "incident_date": date(2026, 11, 20), "claim_id": claim_id, "estimate_hash": digest,
        "total_eur": None, "status": "PENDING", "created_at": datetime.now(timezone.utc),
    }


def test_submission_page_returns_html(api):
    http, connection, _, _ = api
    response = http.get("/")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    assert 'action="/claims/submit"' in response.text
    assert 'type="file" accept=".pdf"' in response.text
    assert "Refresh Status" in response.text
    connection.execute.assert_not_called()


@pytest.mark.parametrize("provided_id", [None, "CLM-DEMO"])
def test_submission_persists_pdf_and_claim_before_start(api, tmp_path, digital_pdf, provided_id):
    http, connection, start, channel = api
    pdf = digital_pdf("Estimate total EUR 850")
    digest = sha256(pdf).hexdigest()

    def execute(query, params):
        if "INSERT INTO claims.claims" in query:
            return Mock(fetchone=Mock(return_value=claim_record(params[0], digest)))
        return Mock(fetchone=Mock(return_value={"policy_id": "POL001"}))

    async def start_after_commit(process_id, variables):
        connection.transaction.return_value.__exit__.assert_called_once_with(None, None, None)
        assert (tmp_path / f"{variables['document_id']}.pdf").read_bytes() == pdf
        return SimpleNamespace(process_instance_key=9007199254740993)

    connection.execute.side_effect = execute
    start.side_effect = start_after_commit
    fields = {**CLAIM_FIELDS, **({"claim_id": provided_id} if provided_id else {})}
    response = http.post("/claims/submit", data=fields, files={"file": ("estimate.pdf", pdf, "application/pdf")})

    assert response.status_code == 201
    result = response.json()
    claim_id, document_id = result["claim_id"], result["document_id"]
    if provided_id is None:
        assert claim_id.startswith("CLM-")
    else:
        assert claim_id == provided_id
    assert result == {"claim_id": claim_id, "document_id": document_id, "estimate_hash": digest,
                      "process_instance_key": "9007199254740993"}
    document_insert, policy_lookup, claim_insert = connection.execute.call_args_list
    assert "INSERT INTO documents.repair_estimates" in document_insert.args[0]
    assert document_insert.args[1] == (document_id, claim_id, "estimate.pdf", f"{document_id}.pdf",
                                       "application/pdf", digest, "Estimate total EUR 850", 1, "digital")
    assert policy_lookup.args[1] == ("POL001",)
    assert claim_insert.args[1] == (claim_id, "POL001", date(2026, 11, 20), "Hit a barrier.", digest, None)
    start.assert_awaited_once_with("Process_0q2h1iz", variables={
        **CLAIM_FIELDS, "claim_id": claim_id, "document_id": document_id, "estimate_hash": digest,
    })
    claims_router.create_insecure_channel.assert_called_once_with(grpc_address="zeebe:26500")
    channel.close.assert_awaited_once()


def test_submission_rejects_non_pdf_before_writing(api, tmp_path):
    http, connection, start, _ = api
    response = http.post("/claims/submit", data=CLAIM_FIELDS,
                         files={"file": ("estimate.txt", b"Estimate", "text/plain")})

    assert response.status_code == 415
    assert list(tmp_path.iterdir()) == []
    connection.execute.assert_not_called()
    start.assert_not_awaited()


@pytest.mark.parametrize("existing_policy,expected_status", [(False, 404), (True, 409)])
def test_rejected_claim_removes_upload(api, tmp_path, digital_pdf, existing_policy, expected_status):
    http, connection, start, _ = api
    connection.execute.return_value.fetchone.side_effect = (
        [{"policy_id": "POL001"}, None] if existing_policy else [None]
    )
    response = http.post("/claims/submit", data={**CLAIM_FIELDS, "claim_id": "CLM-DEMO"},
                         files={"file": ("estimate.pdf", digital_pdf("Estimate"), "application/pdf")})

    assert response.status_code == expected_status
    assert list(tmp_path.iterdir()) == []
    assert connection.transaction.return_value.__exit__.call_args.args[0] is not None
    start.assert_not_awaited()


def test_start_failure_reports_saved_claim(api, tmp_path, digital_pdf):
    http, connection, start, channel = api
    pdf = digital_pdf("Estimate")
    connection.execute.return_value.fetchone.side_effect = [
        {"policy_id": "POL001"}, claim_record("CLM-DEMO", sha256(pdf).hexdigest()),
    ]
    start.side_effect = ProcessDefinitionNotFoundError("Private gateway details", -1)
    response = http.post("/claims/submit", data={**CLAIM_FIELDS, "claim_id": "CLM-DEMO"},
                         files={"file": ("estimate.pdf", pdf, "application/pdf")})

    assert response.status_code == 503
    assert response.json()["detail"]["claim_id"] == "CLM-DEMO"
    assert "Private gateway details" not in response.text
    stored, = tmp_path.iterdir()
    assert stored.read_bytes() == pdf
    connection.transaction.return_value.__exit__.assert_called_once_with(None, None, None)
    channel.close.assert_awaited_once()


def test_submission_is_not_exposed_in_mcp():
    with TestClient(mcp.streamable_http_app()) as client:
        assert client.post("/claims/submit").status_code == 404
    tools = asyncio.run(mcp.list_tools())
    assert all(tool.annotations.readOnlyHint for tool in tools)
    assert {tool.name for tool in tools}.isdisjoint({"submit_claim", "create_claim", "upload_document"})
