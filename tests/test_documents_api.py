"""Document API contract checks without Docker or external services."""

import json
from pathlib import Path
from unittest.mock import Mock

import psycopg
import pytest
from fastapi.testclient import TestClient

from backend.db import get_connection
from backend.main import app

ROOT = Path(__file__).resolve().parents[1]
DOCUMENTS = ROOT / "data/repair_estimates"
EXPECTED = json.loads((ROOT / "tests/fixtures/repair_estimate_expected.json").read_text(encoding="utf-8"))


@pytest.fixture
def api(monkeypatch):
    connection = Mock()
    connection.execute.return_value.fetchone.return_value = {
        "original_filename": "customer estimate.pdf",
        "storage_key": "RE-C001-VALID.pdf",
        "content_type": "application/pdf",
    }
    monkeypatch.setenv("DOCUMENT_STORAGE_DIR", str(DOCUMENTS))
    app.dependency_overrides[get_connection] = lambda: connection
    try:
        with TestClient(app) as client:
            yield client, connection
    finally:
        app.dependency_overrides.clear()


@pytest.mark.parametrize("document_id", list(EXPECTED))
def test_stored_documents_return_original_pdf(api, document_id):
    client, connection = api
    entry = EXPECTED[document_id]
    connection.execute.return_value.fetchone.return_value["storage_key"] = entry["storage_key"]
    response = client.get(f"/documents/{document_id}/content", params={"claim_id": entry["claim_id"]})
    assert response.status_code == 200
    assert response.headers["content-type"] == "application/pdf"
    assert response.content == (DOCUMENTS / entry["storage_key"]).read_bytes()
    assert response.headers["content-disposition"] == "attachment; filename*=utf-8''customer%20estimate.pdf"
    query, parameters = connection.execute.call_args.args
    assert "FROM documents.repair_estimates WHERE document_id = %s AND claim_id = %s" in query
    assert parameters == (document_id, entry["claim_id"])


@pytest.mark.parametrize("document_id,claim_id", [
    ("UNKNOWN", "C001"), ("RE-C001-VALID", "C002"),
    ("RE-C001-VALID.pdf", "C001"), ("..%5C..%5C.env", "C001"),
    ("RE-C001-VALID", "C001' OR 1=1--"),
])
def test_unknown_documents_and_claim_mismatches_return_404(api, document_id, claim_id):
    client, connection = api
    connection.execute.return_value.fetchone.return_value = None
    response = client.get(f"/documents/{document_id}/content", params={"claim_id": claim_id})
    assert response.status_code == 404
    assert response.json() == {"detail": "Document not found"}
    query, parameters = connection.execute.call_args.args
    assert parameters == (document_id.replace("%5C", "\\"), claim_id)
    assert "OR 1=1" not in query


@pytest.mark.parametrize("params", [{}, {"claim_id": ""}])
def test_claim_id_is_required(api, params):
    client, _ = api
    response = client.get("/documents/RE-C001-VALID/content", params=params)
    assert response.status_code == 422


@pytest.mark.parametrize("storage_key", [
    "../outside.pdf", "..\\outside.pdf", "/etc/passwd", "C:\\private.pdf",
    "metadata.json", "missing.pdf", "folder.pdf", "", "bad\x00.pdf",
])
def test_invalid_or_missing_storage_returns_404(api, monkeypatch, tmp_path, storage_key):
    client, connection = api
    (tmp_path / "folder.pdf").mkdir()
    connection.execute.return_value.fetchone.return_value["storage_key"] = storage_key
    monkeypatch.setenv("DOCUMENT_STORAGE_DIR", str(tmp_path))
    response = client.get("/documents/RE-C001-VALID/content", params={"claim_id": "C001"})
    assert response.status_code == 404
    assert response.json() == {"detail": "Document content not found"}


def test_runtime_uses_storage_key_not_customer_filename(api, monkeypatch, tmp_path):
    client, connection = api
    content = (DOCUMENTS / "RE-C001-VALID.pdf").read_bytes()
    (tmp_path / "system-key.pdf").write_bytes(content)
    # Only the system key selects the file, not the customer filename.
    connection.execute.return_value.fetchone.return_value.update(
        original_filename="different.pdf", storage_key="system-key.pdf"
    )
    monkeypatch.setenv("DOCUMENT_STORAGE_DIR", str(tmp_path))
    response = client.get("/documents/RE-C001-VALID/content", params={"claim_id": "C001"})
    assert response.status_code == 200
    assert response.content == content


def test_default_storage_supports_local_backend(api, monkeypatch):
    client, _ = api
    monkeypatch.delenv("DOCUMENT_STORAGE_DIR")
    assert client.get("/documents/RE-C001-VALID/content", params={"claim_id": "C001"}).status_code == 200


def test_symlink_cannot_escape_storage(api, monkeypatch, tmp_path):
    client, connection = api
    fixtures = tmp_path / "fixtures"
    fixtures.mkdir()
    outside = tmp_path / "outside.pdf"
    outside.write_bytes(b"private content")
    try:
        (fixtures / "linked.pdf").symlink_to(outside)
    except OSError:
        pytest.skip("Creating symlinks requires privileges on this platform")
    connection.execute.return_value.fetchone.return_value["storage_key"] = "linked.pdf"
    monkeypatch.setenv("DOCUMENT_STORAGE_DIR", str(fixtures))
    response = client.get("/documents/RE-C001-VALID/content", params={"claim_id": "C001"})
    assert response.status_code == 404


def test_database_failure_uses_existing_503_handler(api):
    client, connection = api
    connection.execute.side_effect = psycopg.OperationalError("private connection details")
    response = client.get("/documents/RE-C001-VALID/content", params={"claim_id": "C001"})
    assert response.status_code == 503
    assert response.json() == {"detail": "Database unavailable"}


def test_openapi_documents_contract(api):
    client, _ = api
    operation = client.get("/openapi.json").json()["paths"]["/documents/{document_id}/content"]["get"]
    assert "application/pdf" in operation["responses"]["200"]["content"]
    assert {"404", "503"}.issubset(operation["responses"])
    assert any(p["name"] == "claim_id" and p["required"] for p in operation["parameters"])

