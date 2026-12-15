"""Opt-in PostgreSQL checks; preservation-test writes are always rolled back."""

from contextlib import contextmanager
from io import BytesIO
import json
import os
from pathlib import Path

from fastapi.testclient import TestClient
from pypdf import PdfReader
import pytest
import psycopg

from backend.db import get_connection
from backend.main import app

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.skipif(
    os.getenv("RUN_DOCUMENTS_DB_TESTS") != "1",
    reason="Set RUN_DOCUMENTS_DB_TESTS=1 with the seeded PostgreSQL database running",
)
def test_legacy_table_is_renamed_without_losing_existing_metadata():
    sql = (ROOT / "db/init/03_documents.sql").read_text(encoding="utf-8")
    statements = "\n".join(line for line in sql.splitlines() if line.strip() not in ("BEGIN;", "COMMIT;"))
    with contextmanager(get_connection)() as connection:
        with connection.transaction(force_rollback=True):
            connection.execute("ALTER TABLE documents.repair_estimates RENAME TO documents")
            connection.execute(
                "UPDATE documents.documents SET original_filename = %s WHERE document_id = %s",
                ("Preserve original customer name.pdf", "RE-C001-VALID"),
            )
            before = connection.execute("SELECT * FROM documents.documents ORDER BY document_id").fetchall()
            policies = connection.execute("SELECT * FROM policy.policies ORDER BY policy_id").fetchall()
            connection.execute(statements)
            connection.execute(statements)
            assert connection.execute("SELECT to_regclass('documents.documents') AS legacy").fetchone()["legacy"] is None
            assert connection.execute("SELECT * FROM documents.repair_estimates ORDER BY document_id").fetchall() == before
            assert connection.execute("SELECT * FROM policy.policies ORDER BY policy_id").fetchall() == policies


@pytest.mark.skipif(
    os.getenv("RUN_DOCUMENTS_DB_TESTS") != "1",
    reason="Set RUN_DOCUMENTS_DB_TESTS=1 with the seeded PostgreSQL database running",
)
def test_initializer_refuses_ambiguous_two_table_state():
    sql = (ROOT / "db/init/03_documents.sql").read_text(encoding="utf-8")
    statements = "\n".join(line for line in sql.splitlines() if line.strip() not in ("BEGIN;", "COMMIT;"))
    with contextmanager(get_connection)() as connection:
        with connection.transaction(force_rollback=True):
            connection.execute("CREATE TABLE documents.documents (LIKE documents.repair_estimates INCLUDING ALL)")
            before = connection.execute("SELECT * FROM documents.repair_estimates ORDER BY document_id").fetchall()
            with pytest.raises(psycopg.errors.RaiseException, match="Both documents.documents"):
                with connection.transaction():
                    connection.execute(statements)
            assert connection.execute("SELECT * FROM documents.repair_estimates ORDER BY document_id").fetchall() == before
            assert connection.execute("SELECT * FROM documents.documents").fetchall() == []


@pytest.mark.skipif(
    os.getenv("RUN_DOCUMENTS_DB_TESTS") != "1",
    reason="Set RUN_DOCUMENTS_DB_TESTS=1 with the seeded PostgreSQL database running",
)
def test_reinitialization_preserves_existing_metadata_and_policies():
    # Replace only the script's transaction boundary so the test can roll back ALL changes.
    sql = (ROOT / "db/init/03_documents.sql").read_text(encoding="utf-8")
    statements = "\n".join(line for line in sql.splitlines() if line.strip() not in ("BEGIN;", "COMMIT;"))
    with contextmanager(get_connection)() as connection:
        with connection.transaction(force_rollback=True):
            connection.execute(
                "UPDATE documents.repair_estimates SET original_filename = %s WHERE document_id = %s",
                ("Existing customer filename.pdf", "RE-C001-VALID"),
            )
            before = connection.execute("SELECT * FROM documents.repair_estimates ORDER BY document_id").fetchall()
            policies = connection.execute("SELECT * FROM policy.policies ORDER BY policy_id").fetchall()
            for _ in range(2):
                connection.execute(statements)
                assert connection.execute("SELECT * FROM documents.repair_estimates ORDER BY document_id").fetchall() == before
                assert connection.execute("SELECT * FROM policy.policies ORDER BY policy_id").fetchall() == policies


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
            "FROM documents.repair_estimates WHERE document_id = ANY(%s)", (list(expected),)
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
