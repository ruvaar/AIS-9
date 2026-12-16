from hashlib import sha256
import subprocess
from unittest.mock import Mock

from fastapi.testclient import TestClient
import pymupdf
import pytest
import pytesseract

from backend.db import get_connection
from backend.documents import extraction, service
from backend.main import app


def estimate_pdf(*pages):
    with pymupdf.open() as pdf:
        for kind in pages:
            page = pdf.new_page(width=400, height=150)
            if kind in ("scan", "hybrid"):
                with pymupdf.open() as source:
                    original = source.new_page(width=400, height=150)
                    original.insert_text((30, 70), "Estimate EUR 690.00", fontsize=24)
                    page.insert_image(page.rect, pixmap=original.get_pixmap(dpi=200))
                if kind == "hybrid":
                    page.insert_text((30, 20), "Header")
            else:
                page.insert_text((30, 70), kind)
        return pdf.tobytes()


@pytest.mark.parametrize("text", ["Repairs EUR 95.00", "EUR 1.275,50\nParts and labour"])
def test_digital_estimates_do_not_invoke_ocr(monkeypatch, digital_pdf, text):
    monkeypatch.setattr(extraction, "_ocr_page", Mock(side_effect=AssertionError("Unexpected OCR")))
    result = extraction._extract_pages(digital_pdf(text))
    assert result.extraction_method == "digital" and result.page_count == 1
    assert result.text == text


@pytest.mark.parametrize("pages,method", [
    (["scan"], "ocr"), (["First", "scan", "Last"], "mixed"),
])
def test_only_scanned_pages_are_rendered_and_order_is_preserved(monkeypatch, pages, method):
    recognize = Mock(return_value="Estimate EUR 690.00\n")
    monkeypatch.setattr(pytesseract, "image_to_string", recognize)
    result = extraction._extract_pages(estimate_pdf(*pages))
    assert result.extraction_method == method and result.page_count == len(pages)
    expected = ["Estimate EUR 690.00" if page == "scan" else page for page in pages]
    if len(pages) > 1:
        expected = [f"--- Page {i} of {len(pages)} ---\n{text}" for i, text in enumerate(expected, 1)]
    assert result.text.split("\n\n") == expected
    recognize.assert_called_once()
    assert recognize.call_args.args[0].getextrema()[0] < 255  # Rendered pixels include ink.
    assert recognize.call_args.kwargs["timeout"] > 0


@pytest.mark.parametrize("error,code", [
    (pytesseract.TesseractNotFoundError(), "OCR_UNAVAILABLE"),
    (pytesseract.TesseractError(1, "private engine details"), "OCR_FAILED"),
    (RuntimeError("Tesseract process timeout"), "EXTRACTION_TIMEOUT"),
])
def test_ocr_failures_do_not_return_partial_text(monkeypatch, error, code):
    monkeypatch.setattr(pytesseract, "image_to_string", Mock(side_effect=error))
    result = extraction._extract_pages(estimate_pdf("First", "scan"))
    assert result.error == code and result.page_count == 2 and not result.text


def test_extraction_limits(monkeypatch):
    assert extraction.extract_pdf(b"x" * (extraction.MAX_PDF_BYTES + 1)).error == "PDF_LIMIT_EXCEEDED"
    monkeypatch.setattr(extraction, "MAX_PAGES", 1)
    assert extraction._extract_pages(estimate_pdf("First", "Last")).error == "PDF_LIMIT_EXCEEDED"
    monkeypatch.setattr(extraction, "MAX_PIXELS", 100)
    assert extraction._extract_pages(estimate_pdf("scan")).error == "PDF_LIMIT_EXCEEDED"
    monkeypatch.setattr(subprocess, "run", Mock(side_effect=subprocess.TimeoutExpired("parser", 20)))
    assert extraction.extract_pdf(b"content").error == "EXTRACTION_TIMEOUT"


def test_text_endpoint_checks_association_and_never_writes(tmp_path, monkeypatch):
    metadata = {"storage_key": "test.pdf"}
    connection = Mock()
    connection.execute.return_value.fetchone.return_value = None
    monkeypatch.setitem(app.dependency_overrides, get_connection, lambda: connection)
    monkeypatch.setenv("DOCUMENT_STORAGE_DIR", str(tmp_path))
    path = tmp_path / "test.pdf"
    params = {"document_id": "DOC"}
    with TestClient(app) as client:
        assert client.get("/documents/C001/text").status_code == 422
        response = client.get("/documents/C001/text", params=params)
        assert response.status_code == 404 and not response.json()["found"]
        connection.execute.return_value.fetchone.return_value = metadata
        assert client.get("/documents/C001/text", params=params).status_code == 404
        path.write_bytes(estimate_pdf("scan"))
        monkeypatch.setenv("TESSERACT_CMD", str(tmp_path / "missing-tesseract"))
        response = client.get("/documents/C001/text", params=params)
        assert response.status_code == 503 and response.json()["error"] == "OCR_UNAVAILABLE"
        metadata.update(extracted_text="Stored OCR", page_count=1, extraction_method="ocr",
                        sha256_hash=sha256(path.read_bytes()).hexdigest())
        response = client.get("/documents/C001/text", params=params)
        assert response.json() == {
            "found": True, "claim_id": "C001", "document_id": "DOC", "text": "Stored OCR",
            "page_count": 1, "extraction_method": "ocr", "readable": True, "error": None,
        }
        path.write_bytes(b"changed")
        response = client.get("/documents/C001/text", params=params)
        assert not response.json()["readable"] and not response.json()["text"]
    for call in connection.execute.call_args_list:
        query, parameters = call.args
        assert query.startswith("SELECT ") and parameters == ("DOC", "C001")


def test_mixed_upload_persists_complete_text_and_original_hash(monkeypatch, tmp_path):
    from unittest.mock import MagicMock

    connection = MagicMock()
    monkeypatch.setitem(app.dependency_overrides, get_connection, lambda: connection)
    monkeypatch.setenv("DOCUMENT_STORAGE_DIR", str(tmp_path))
    monkeypatch.setattr(service, "extract_pdf", extraction._extract_pages)
    monkeypatch.setattr(pytesseract, "image_to_string", Mock(return_value="Estimate EUR 690.00"))
    content = estimate_pdf("First", "scan", "Last")
    with TestClient(app) as client:
        response = client.post("/documents/upload", data={"claim_id": "C001"},
                               files={"file": ("sample.pdf", content, "application/pdf")})
    assert response.status_code == 201
    assert response.json()["sha256_hash"] == sha256(content).hexdigest()
    assert next(tmp_path.iterdir()).read_bytes() == content
    assert connection.execute.call_args.args[1][-3:] == (
        "--- Page 1 of 3 ---\nFirst\n\n--- Page 2 of 3 ---\nEstimate EUR 690.00\n\n--- Page 3 of 3 ---\nLast",
        3, "mixed",
    )


def test_digital_header_does_not_hide_scan(monkeypatch):
    recognize = Mock(return_value="Header\nEstimate EUR 690.00")
    monkeypatch.setattr(pytesseract, "image_to_string", recognize)
    monkeypatch.setenv("OCR_LANGUAGE", "eng+slv")
    result = extraction._extract_pages(estimate_pdf("hybrid"))
    assert result.text == "Header\nEstimate EUR 690.00" and result.extraction_method == "ocr"
    assert recognize.call_args.kwargs["lang"] == "eng+slv"


def test_character_limit_includes_page_boundaries(monkeypatch):
    monkeypatch.setattr(extraction, "MAX_TEXT_CHARS", 20)
    result = extraction._extract_pages(estimate_pdf("First", "Second"))
    assert result.error == "PDF_LIMIT_EXCEEDED" and not result.text
