"""Tests run inside the disposable Compose runner, never against host defaults."""
from hashlib import sha256
import json
import os
from pathlib import Path
import re

import httpx
import psycopg
from psycopg.rows import dict_row
import pytest


@pytest.fixture(scope="session", autouse=True)
def db():
    if not (re.fullmatch(r"ais9test-[a-f0-9]{12}", os.getenv("TEST_PROJECT", ""))
            and os.getenv("DATABASE_URL") == "postgresql://evaluator:disposable@db:5432/evaluation"
            and os.getenv("BACKEND_BASE_URL") == "http://backend:8001"
            and os.getenv("MCP_SERVER_URL") == "http://127.0.0.1:8000/mcp"
            and Path("/.dockerenv").exists()):
        pytest.fail("Use scripts/run_integration_tests.py inside an isolated project")
    with psycopg.connect(os.environ["DATABASE_URL"], row_factory=dict_row, autocommit=True) as conn:
        assert conn.execute("SELECT current_database() AS name").fetchone()["name"] == "evaluation"
        assert conn.execute("SELECT 1 FROM pg_extension WHERE extname='vector'").fetchone()
        assert not conn.execute("SELECT 1 FROM documents.repair_estimates").fetchone()
        assert not any(Path("/documents").iterdir())
        assert not conn.execute("SELECT 1 FROM claims.claims").fetchone()
        manifest = Path("logs/inputs.json")
        history = json.loads(manifest.read_text())["history"] if manifest.is_file() else []
        for row in history:
            assert sha256(Path(row["estimate_pdf"]).read_bytes()).hexdigest() == row["estimate_sha256"]
            conn.execute(
                """INSERT INTO claims.claims
                   (claim_id, policy_id, incident_date, incident_text, estimate_hash,
                    total_eur, status, decision, created_at)
                   VALUES (%(claim_id)s, %(policy_id)s, %(incident_date)s, %(incident_text)s,
                           %(estimate_sha256)s, %(total_eur)s, %(status)s, %(decision)s,
                           %(incident_date)s::date + 2)""", row)
        yield conn
        assert {r["claim_id"] for r in conn.execute("SELECT claim_id FROM claims.claims")} == {
            r["claim_id"] for r in history
        }


@pytest.fixture(scope="session")
def api(db):
    with httpx.Client(base_url=os.environ["BACKEND_BASE_URL"], timeout=35, trust_env=False) as client:
        yield client


@pytest.fixture
def upload(api):
    def submit(claim_id, content):
        response = api.post("/documents/upload", data={"claim_id": claim_id},
                            files={"file": ("estimate.pdf", content, "application/pdf")})
        assert response.status_code == 201, response.text
        result = response.json()
        assert result["claim_id"] == claim_id
        assert result["sha256_hash"] == sha256(content).hexdigest()
        assert re.fullmatch(r"upload-[0-9a-f]{32}", result["document_id"])
        return result
    return submit
