"""Document API contract checks without Docker or external services."""

from hashlib import sha256
import json
from pathlib import Path
from unittest.mock import MagicMock

import psycopg
import pytest
from fastapi.testclient import TestClient

from backend.db import get_connection
from backend.documents import router as documents_router
from backend.main import app

ROOT = Path(__file__).resolve().parents[1]
DOCUMENTS = ROOT / "data/repair_estimates"
EXPECTED = json.loads((ROOT / "tests/fixtures/repair_estimate_expected.json").read_text(encoding="utf-8"))


@pytest.fixture
def api(monkeypatch):
    connection = MagicMock()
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


def test_upload_stores_original_bytes_and_supports_content_and_metadata(api, monkeypatch, tmp_path):
    client, connection = api
    monkeypatch.setenv("DOCUMENT_UPLOAD_DIR", str(tmp_path))
    payload = b"%PDF-1.7\r\nUnreadable PDF"
    original_filename = "..\\customer.pdf"
    response = client.post("/documents/upload", data={"claim_id": "C001"},
                           files={"file": (original_filename, payload, "application/pdf")})
    assert response.status_code == 201
    document_id = response.json()["document_id"]
    digest = sha256(payload).hexdigest()
    assert response.json() == {"claim_id": "C001", "document_id": document_id, "sha256_hash": digest}
    stored, = tmp_path.iterdir()
    assert stored.name == f"{document_id}.pdf"
    assert stored.read_bytes() == payload
    assert connection.execute.call_args.args[1] == (
        document_id, "C001", original_filename, stored.name, "application/pdf", digest, None, None, None,
    )
    connection.transaction.return_value.__exit__.assert_called_once_with(None, None, None)

    metadata = {
        "claim_id": "C001", "document_id": document_id, "sha256_hash": digest,
        "storage_key": stored.name, "original_filename": original_filename,
        "content_type": "application/pdf", "created_at": "2026-12-15T00:00:00Z", "page_count": None,
    }
    connection.execute.return_value.fetchone.return_value = metadata
    response = client.get("/documents/C001/meta", params={"document_id": document_id})
    assert response.status_code == 200 and response.json() == metadata
    assert connection.execute.call_args.args[1] == (document_id, "C001")
    response = client.get(f"/documents/{document_id}/content", params={"claim_id": "C001"})
    assert response.status_code == 200 and response.content == payload
    assert response.headers["content-disposition"] == 'attachment; filename="customer.pdf"'


@pytest.mark.parametrize("filename,media,payload,claim,status", [
    ("test.txt", "application/pdf", b"pdf", "C001", 415),
    ("test.pdf", "text/plain", b"pdf", "C001", 415),
    ("test.pdf", "application/pdf", b"", "C001", 400),
    ("test.pdf", "application/pdf", b"12345", "C001", 413),
    ("test.pdf", "application/pdf", b"pdf", " ", 422),
    ("test.pdf", "application/pdf", b"pdf", "C001/other", 422),
    ("test.pdf", "application/pdf", b"pdf", "..", 422),
])
def test_invalid_upload_does_not_store_or_insert(api, monkeypatch, tmp_path, filename, media, payload, claim, status):
    client, connection = api
    monkeypatch.setenv("DOCUMENT_UPLOAD_DIR", str(tmp_path))
    monkeypatch.setattr(documents_router, "MAX_UPLOAD_BYTES", 4)
    response = client.post("/documents/upload", data={"claim_id": claim}, files={"file": (filename, payload, media)})
    assert response.status_code == status
    assert not list(tmp_path.iterdir())
    connection.execute.assert_not_called()


def test_metadata_requires_document_id_and_checks_claim_association(api):
    client, connection = api
    connection.execute.return_value.fetchone.return_value = None
    assert client.get("/documents/C001/meta").status_code == 422
    response = client.get("/documents/C002/meta", params={"document_id": "RE-C001-VALID"})
    assert response.status_code == 404
    assert connection.execute.call_args.args[1] == ("RE-C001-VALID", "C002")


def test_upload_storage_failure_does_not_insert(api, monkeypatch, tmp_path):
    client, connection = api
    blocked = tmp_path / "not-a-directory"
    blocked.write_text("unchanged", encoding="utf-8")
    monkeypatch.setenv("DOCUMENT_UPLOAD_DIR", str(blocked))
    response = client.post("/documents/upload", data={"claim_id": "C001"},
                           files={"file": ("test.pdf", b"damaged", "application/pdf")})
    assert response.status_code == 503
    assert response.json() == {"detail": "Document storage unavailable"}
    assert blocked.read_text(encoding="utf-8") == "unchanged"
    connection.execute.assert_not_called()


@pytest.mark.parametrize("stage", ["insert", "commit"])
def test_failed_database_write_removes_saved_file(api, monkeypatch, tmp_path, stage):
    client, connection = api
    monkeypatch.setenv("DOCUMENT_UPLOAD_DIR", str(tmp_path))

    def fail(*args):
        stored, = tmp_path.iterdir()
        assert stored.read_bytes() == b"damaged"
        raise psycopg.OperationalError("private connection details")

    if stage == "insert":
        connection.execute.side_effect = fail
    else:
        connection.transaction.return_value.__exit__.side_effect = fail
    response = client.post("/documents/upload", data={"claim_id": "C001"},
                           files={"file": ("test.pdf", b"damaged", "application/pdf")})
    assert response.status_code == 503
    assert response.json() == {"detail": "Database unavailable"}
    assert not list(tmp_path.iterdir())

