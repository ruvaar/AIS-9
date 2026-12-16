import asyncio
from io import BytesIO
import json
from unittest.mock import Mock

import httpx
import pytest
from fastapi.testclient import TestClient
from mcp.server.fastmcp.exceptions import ToolError
from pypdf import PdfWriter

from backend.db import get_connection
from backend.documents import extraction, service
from backend.main import app
from mcp_server import data_source, server
from mcp_server.schemas import EstimateTextResult


@pytest.fixture
def backend(monkeypatch, tmp_path):
    # No filesystem lookup, embeddings or model calls should occur inside the tool.
    monkeypatch.setattr(data_source, "get_embeddings", Mock(side_effect=AssertionError("No embeddings")))
    monkeypatch.setenv("BACKEND_BASE_URL", "http://backend.test/")
    calls = []
    connection = Mock()
    connection.execute.return_value.fetchone.return_value = {"storage_key": "estimate.pdf"}
    monkeypatch.setitem(app.dependency_overrides, get_connection, lambda: connection)
    monkeypatch.setenv("DOCUMENT_STORAGE_DIR", str(tmp_path))
    # Keep PDF scenarios end-to-end through the real FastAPI route. No external
    # Tesseract required for the blank-page cases.
    monkeypatch.setattr(service, "extract_pdf", extraction._extract_pages)
    monkeypatch.setattr(extraction, "_ocr_page", lambda content, index: "")

    def install(status=200, content=b"", content_type="application/pdf", error=None):
        def handler(request):
            calls.append(request)
            if error:
                raise error("private backend details", request=request)
            if status == 200 and content_type.startswith("application/pdf"):
                (tmp_path / "estimate.pdf").write_bytes(content)
                with TestClient(app) as api:
                    return api.get(request.url.raw_path.decode())
            return httpx.Response(status, content=content, headers={"content-type": content_type})

        client = httpx.Client(transport=httpx.MockTransport(handler))
        monkeypatch.setattr(httpx, "get", client.get)
        return client

    yield install, calls


@pytest.mark.parametrize("text", ["Parts EUR 41.00", "Total\nEUR 1.250,00"])
def test_extracts_digital_text_through_mcp(backend, digital_pdf, text):
    install, calls = backend
    with install(content=digital_pdf(text)):
        _, structured = asyncio.run(server.mcp.call_tool(
            "get_estimate_text", {"claim_id": "claim", "document_id": "doc"}
        ))
    result = EstimateTextResult.model_validate(structured)
    assert result.claim_id == "claim" and result.document_id == "doc"
    assert result.found and result.readable and result.extraction_method == "digital"
    assert result.page_count == 1 and result.error is None and not result.retryable
    assert result.text == text
    assert len(calls) == 1
    assert calls[0].url.path == "/documents/claim/text"
    assert calls[0].url.params["document_id"] == "doc"


@pytest.mark.parametrize("status,error,retryable", [
    (404, "DOCUMENT_UNAVAILABLE", False),
    (400, "BACKEND_ERROR", False), (401, "BACKEND_ERROR", False),
    (403, "BACKEND_ERROR", False), (422, "BACKEND_ERROR", False),
    (302, "BACKEND_ERROR", False), (429, "BACKEND_UNAVAILABLE", True),
    (408, "BACKEND_UNAVAILABLE", True),
    (500, "BACKEND_UNAVAILABLE", True), (503, "BACKEND_UNAVAILABLE", True),
])
def test_backend_statuses_are_explicit(backend, status, error, retryable):
    install, _ = backend
    with install(status, content=b"private backend details"):
        result = data_source.fetch_estimate_text("C001", "DOC")
    assert result.error == error and result.retryable == retryable
    assert result.page_count == 0 and result.text == ""
    assert "private" not in result.model_dump_json()


@pytest.mark.parametrize("failure", [httpx.ReadTimeout, httpx.ConnectError])
def test_network_failures_are_retryable(backend, failure):
    install, _ = backend
    with install(error=failure):
        result = data_source.fetch_estimate_text("C001", "DOC")
    assert result.error == "BACKEND_UNAVAILABLE" and result.retryable


@pytest.mark.parametrize("error", ["OCR_FAILED", "OCR_UNAVAILABLE", "EXTRACTION_TIMEOUT"])
def test_ocr_infrastructure_error_remains_technical(backend, error):
    install, _ = backend
    payload = {"found": True, "readable": False, "claim_id": "C001", "document_id": "DOC",
               "page_count": 2, "text": "", "error": error, "extraction_method": None}
    with install(status=503, content=json.dumps(payload).encode(), content_type="application/json"):
        result = data_source.fetch_estimate_text("C001", "DOC")
    assert result.error == error and result.retryable
    assert result.found and not result.readable and result.page_count == 2 and not result.text


@pytest.mark.parametrize("content,content_type,error", [
    (b"not a PDF", "application/pdf", "UNREADABLE_PDF"),
    (b"", "application/pdf", "UNREADABLE_PDF"),
    (b"<html>not a PDF</html>", "text/html", "BACKEND_ERROR"),
])
def test_invalid_content_is_not_an_infrastructure_error(backend, content, content_type, error):
    install, _ = backend
    with install(content=content, content_type=content_type):
        result = data_source.fetch_estimate_text("C001", "DOC")
    assert result.error == error and not result.retryable
    assert result.text == ""


@pytest.mark.parametrize("encrypted", [False, True])
def test_empty_and_encrypted_pdfs(backend, encrypted):
    writer = PdfWriter()
    writer.add_blank_page(width=100, height=100)
    if encrypted:
        writer.encrypt("secret")
    content = BytesIO()
    writer.write(content)
    install, _ = backend
    with install(content=content.getvalue()):
        result = data_source.fetch_estimate_text("C001", "DOC")
    assert result.error == ("ENCRYPTED_PDF" if encrypted else "EMPTY_TEXT")
    assert result.page_count == (0 if encrypted else 1)
    assert not result.retryable and not result.text


def test_preserves_page_order_and_count(backend, digital_pdf):
    install, _ = backend
    with install(content=digital_pdf("First", "Second"), content_type="application/pdf; charset=binary"):
        result = data_source.fetch_estimate_text("C001", "DOC")
    assert result.page_count == 2 and result.error is None
    assert result.text == "--- Page 1 of 2 ---\nFirst\n\n--- Page 2 of 2 ---\nSecond"


def test_partially_readable_document_does_not_return_incomplete_financial_text(backend, digital_pdf):
    install, _ = backend
    with install(content=digital_pdf("First", "")):
        result = data_source.fetch_estimate_text("C001", "DOC")
    assert result.error == "EMPTY_TEXT" and result.page_count == 2
    assert result.text == "" and not result.retryable


def test_identifiers_are_encoded_and_forwarded_not_locally_validated(backend):
    install, calls = backend
    with install(status=404):
        result = data_source.fetch_estimate_text("another claim & value", "doc/?#")
    assert result.error == "DOCUMENT_UNAVAILABLE"
    assert calls[0].url.raw_path.startswith(b"/documents/another%20claim%20%26%20value/text?")
    assert calls[0].url.params["document_id"] == "doc/?#"


@pytest.mark.parametrize("arguments", [
    {}, {"claim_id": "C001"}, {"document_id": "DOC"},
    {"claim_id": "", "document_id": "DOC"},
    {"claim_id": "C001", "document_id": "   "},
])
def test_invalid_mcp_input_fails_before_backend(monkeypatch, arguments):
    lookup = Mock()
    monkeypatch.setattr(server, "fetch_estimate_text", lookup)
    with pytest.raises(ToolError):
        asyncio.run(server.mcp.call_tool("get_estimate_text", arguments))
    lookup.assert_not_called()


def test_document_metadata_tool_uses_get_and_returns_persisted_hash(backend):
    install, calls = backend
    metadata = {
        "claim_id": "C001", "document_id": "DOC", "original_filename": "estimate.pdf",
        "storage_key": "upload-test.pdf", "content_type": "application/pdf",
        "sha256_hash": "a" * 64, "page_count": None, "created_at": "2026-12-15T00:00:00Z",
    }
    with install(content=json.dumps(metadata).encode(), content_type="application/json"):
        _, structured = asyncio.run(server.mcp.call_tool(
            "get_claim_document_meta", {"claim_id": "C001", "document_id": "DOC"}
        ))
    assert structured == metadata
    request, = calls
    assert request.method == "GET"
    assert request.url.path == "/documents/C001/meta"
    assert dict(request.url.params) == {"document_id": "DOC"}


def test_document_metadata_tool_propagates_not_found(backend):
    install, _ = backend
    with install(status=404):
        with pytest.raises(ToolError, match="Document not found for this claim"):
            asyncio.run(server.mcp.call_tool(
                "get_claim_document_meta", {"claim_id": "C002", "document_id": "DOC"}
            ))
