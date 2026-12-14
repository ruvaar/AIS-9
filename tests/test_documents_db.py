"""Opt-in integration test against the seeded PostgreSQL database; no writes."""

from contextlib import contextmanager
from io import BytesIO
import json
import os
from pathlib import Path

from fastapi.testclient import TestClient
from pypdf import PdfReader
import pytest

from backend.db import get_connection
from backend.main import app

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.skipif(
    os.getenv("RUN_DOCUMENTS_DB_TESTS") != "1",
    reason="Set RUN_DOCUMENTS_DB_TESTS=1 with the seeded PostgreSQL database running",
)
def test_seeded_documents_through_real_database(monkeypatch):
    expected = json.loads(
        (ROOT / "tests/fixtures/repair_estimate_expected.json").read_text(encoding="utf-8")
    )
    storage = ROOT / "data/repair_estimates"
    monkeypatch.setenv("DOCUMENT_STORAGE_DIR", str(storage))
    # Use the real psycopg dependency, not SQL parsing or mocked query results.
    with contextmanager(get_connection)() as connection:
        rows = connection.execute(
            "SELECT document_id, claim_id, original_filename, storage_key, content_type, created_at "
            "FROM documents.documents WHERE document_id = ANY(%s)", (list(expected),)
        ).fetchall()
    assert {row["document_id"] for row in rows} == set(expected)
    with TestClient(app) as client:
        for row in rows:
            document_id = row["document_id"]
            oracle = expected[document_id]
            assert row["claim_id"] == oracle["claim_id"]
            assert row["storage_key"] == oracle["storage_key"]
            assert row["original_filename"] != row["storage_key"]
            assert row["content_type"] == "application/pdf"
            assert row["created_at"] is not None
            response = client.get(
                f"/documents/{document_id}/content", params={"claim_id": row["claim_id"]}
            )
            assert response.status_code == 200
            assert response.headers["content-type"] == "application/pdf"
            assert response.content == (storage / row["storage_key"]).read_bytes()
            text = PdfReader(BytesIO(response.content)).pages[0].extract_text()
            assert document_id in text and "SYNTHETIC DOCUMENT" in text
            mismatch = client.get(
                f"/documents/{document_id}/content", params={"claim_id": "UNRELATED-CLAIM"}
            )
            assert mismatch.status_code == 404
        assert client.get(
            "/documents/UNKNOWN/content", params={"claim_id": "C001"}
        ).status_code == 404
