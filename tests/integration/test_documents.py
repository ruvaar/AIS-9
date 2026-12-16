import asyncio
import json
import os
from pathlib import Path
import time

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
import psycopg
import pymupdf
import pytest

from agents.assessment_agent.agent import run_assessment_agent

STORAGE = Path("/documents")


def new_pdf():
    with pymupdf.open() as pdf:
        pdf.new_page().insert_text((60, 80), "Previously unseen estimate EUR 129.42")
        return pdf.tobytes()


async def tool(name, claim_id, document_id):
    async with (
        httpx.AsyncClient(timeout=35) as client,
        streamable_http_client(os.environ["MCP_SERVER_URL"], http_client=client) as (read, write, _),
        ClientSession(read, write) as session,
    ):
        await session.initialize()
        tools = (await session.list_tools()).tools
        assert {t.name for t in tools} == {
            "get_claim_document_meta", "get_estimate_text", "get_policy_details",
            "search_policy_terms", "check_duplicate_estimate", "get_claim_history",
        }
        assert all(t.annotations.readOnlyHint and not t.annotations.destructiveHint for t in tools)
        return await session.call_tool(name, {"claim_id": claim_id, "document_id": document_id})


def row(db, doc):
    return db.execute("SELECT xmin, * FROM documents.repair_estimates WHERE document_id=%s",
                      (doc,)).fetchone()


def test_upload_cache_integrity_and_retry(db, api, upload):
    content = new_pdf()
    first = upload("new", content)
    doc = first["document_id"]
    other = upload("another", content)
    assert doc != other["document_id"] and first["sha256_hash"] == other["sha256_hash"]
    stored = row(db, doc)
    assert stored["extraction_method"] == "digital" and stored["page_count"] == 1
    assert "129.42" in stored["extracted_text"]
    assert stored["storage_key"] == doc + ".pdf"
    assert (STORAGE / stored["storage_key"]).read_bytes() == content
    url = f"/documents/{doc}/content"
    assert api.get(url, params={"claim_id": "new"}).content == content
    assert api.get(url, params={"claim_id": "another"}).status_code == 404
    meta = asyncio.run(tool("get_claim_document_meta", "new", doc))
    assert meta.structuredContent["sha256_hash"] == first["sha256_hash"]
    assert asyncio.run(tool("get_claim_document_meta", "another", doc)).isError
    assert asyncio.run(tool("get_estimate_text", "another", doc)).structuredContent["error"] == "DOCUMENT_UNAVAILABLE"

    # A distinct cached value proves that a successful extraction isn't repeated.
    for cached in ("cached evidence", None):
        db.execute("UPDATE documents.repair_estimates SET extracted_text=%s WHERE document_id=%s",
                   (cached, doc))
        before = row(db, doc)
        result = asyncio.run(tool("get_estimate_text", "new", doc)).structuredContent
        assert result["text"] == (cached or stored["extracted_text"])
        assert row(db, doc) == before  # including PostgreSQL row version, even on retry
    (STORAGE / stored["storage_key"]).write_bytes(b"tampered")
    assert api.get(url, params={"claim_id": "new"}).status_code == 409
    result = asyncio.run(tool("get_estimate_text", "new", doc)).structuredContent
    assert result["error"] == "UNREADABLE_PDF" and not result["text"]


def test_storage_symlink_cannot_escape(db, api, upload):
    doc = upload("owner", new_pdf())["document_id"]
    path = STORAGE / row(db, doc)["storage_key"]
    path.unlink()
    path.symlink_to("/etc/hosts")
    assert api.get(f"/documents/{doc}/content", params={"claim_id": "owner"}).status_code == 404
    assert asyncio.run(tool("get_estimate_text", "owner", doc)).structuredContent["error"] == "DOCUMENT_UNAVAILABLE"


def test_unreadable_is_preserved_and_reviewed_without_llm(db, api, upload):
    doc = upload("broken", b"broken")["document_id"]
    before = row(db, doc)
    assert before["extracted_text"] is None
    assert api.get(f"/documents/{doc}/content", params={"claim_id": "broken"}).content == b"broken"
    result = run_assessment_agent("broken", doc)
    assert result["assessment_error"] == "UNREADABLE_PDF" and result["assessment_needs_review"]
    assert result["assessment_failure_type"] == "document" and result["total_eur"] is None
    assert row(db, doc) == before


def test_real_insert_failure_rolls_back_and_removes_file(db, api):
    files = set(STORAGE.iterdir())
    db.execute("ALTER TABLE documents.repair_estimates ADD CONSTRAINT fail_insert "
               "CHECK (claim_id <> 'fail-insert') NOT VALID")
    try:
        response = api.post("/documents/upload", data={"claim_id": "fail-insert"},
                            files={"file": ("estimate.pdf", new_pdf(), "application/pdf")})
        assert response.status_code == 503
        assert files == set(STORAGE.iterdir())
        assert not db.execute("SELECT 1 FROM documents.repair_estimates WHERE claim_id='fail-insert'").fetchone()
    finally:
        db.execute("ALTER TABLE documents.repair_estimates DROP CONSTRAINT fail_insert")


def test_backend_failure_is_retryable(db):
    db.execute("ALTER TABLE documents.repair_estimates RENAME TO unavailable")
    try:
        result = run_assessment_agent("any", "any")
        assert result["assessment_error"] == "BACKEND_UNAVAILABLE"
        assert result["assessment_failure_type"] == "technical" and result["assessment_retryable"]
    finally:
        db.execute("ALTER TABLE documents.unavailable RENAME TO repair_estimates")


def test_legacy_migration_is_idempotent_and_refuses_conflicts(db, upload):
    doc = upload("legacy", new_pdf())["document_id"]
    before = row(db, doc)
    sql = Path("03_documents.sql").read_text()
    statements = "\n".join(line for line in sql.splitlines() if line.strip() not in ("BEGIN;", "COMMIT;"))
    with db.transaction(force_rollback=True):
        db.execute("ALTER TABLE documents.repair_estimates RENAME TO documents")
        db.execute(statements)
        db.execute(statements)
        assert row(db, doc) == before
        db.execute("CREATE TABLE documents.documents (LIKE documents.repair_estimates INCLUDING ALL)")
        with pytest.raises(psycopg.errors.RaiseException, match="Both documents.documents"):
            with db.transaction():
                db.execute(statements)
        assert row(db, doc) == before


@pytest.mark.skipif(not Path("logs/inputs.json").is_file(), reason="Optional evaluation: select --dataset")
def test_evaluation_uploads_and_duplicate_history(api, db, upload):
    inputs = json.loads(Path("logs/inputs.json").read_text())
    next_call = 0
    for claim, filename in inputs["documents"].items():
        content = Path(filename).read_bytes()
        submission = upload(claim, content)
        doc = submission["document_id"]
        digest = submission["sha256_hash"]
        stored = row(db, doc)
        assert stored["sha256_hash"] == digest
        assert api.get(f"/documents/{doc}/content", params={"claim_id": claim}).content == content
        evidence = asyncio.run(tool("get_estimate_text", claim, doc)).structuredContent
        assert (evidence["claim_id"], evidence["document_id"]) == (claim, doc)
        assert evidence["text"] == (stored["extracted_text"] or "")
        duplicates = api.get("/claims/duplicate-check", params={
            "estimate_hash": digest, "exclude_claim_id": claim,
        }).raise_for_status().json()
        assert sorted(duplicates["matching_claim_ids"]) == sorted(
            r["claim_id"] for r in inputs["history"] if r["estimate_sha256"] == digest
        )
        actual = {**submission, "pdf": {k: v for k, v in evidence.items() if k != "text"},
                  "duplicates": duplicates["matching_claim_ids"]}
        if os.getenv("LIVE_ASSESSMENT") == "1":
            time.sleep(max(0, next_call - time.monotonic()))
            next_call = time.monotonic() + int(os.getenv("CASE_INTERVAL", "0"))
            actual["assessment"] = run_assessment_agent(claim, doc)
        with Path("logs/actual.jsonl").open("a") as out:
            print(json.dumps(actual), file=out)
        assessment = actual.get("assessment", {})
        print(claim, evidence["extraction_method"], assessment.get("assessment_error") or
              assessment.get("validation_errors"), flush=True)
        assert row(db, doc) == stored
