"""Bounded digital extraction with per-page OCR for repair estimates."""

from io import BytesIO
import os
from pathlib import Path
import subprocess
import sys

from pypdf import PdfReader
from pypdf.errors import PyPdfError

from backend.documents.schemas import PDFExtraction

MAX_PDF_BYTES = 10 * 1024 * 1024
MAX_PAGES = 20
MAX_TEXT_CHARS = 100_000
MAX_PIXELS = 12_000_000
OCR_DPI = 200
EXTRACTION_SECONDS = 20
TECHNICAL_ERRORS = {"OCR_UNAVAILABLE", "OCR_FAILED", "EXTRACTION_TIMEOUT", "BACKEND_UNAVAILABLE"}


def extract_pdf(content: bytes) -> PDFExtraction:
    if len(content) > MAX_PDF_BYTES:
        return PDFExtraction(error="PDF_LIMIT_EXCEEDED")
    # Isolate native rendering from concurrent FastAPI threads. The deadline covers
    # parsing and rendering as well as OCR, even if a damaged PDF stalls a parser.
    try:
        process = subprocess.run(
            [sys.executable, "-m", "backend.documents.extraction"],
            cwd=Path(__file__).resolve().parents[2], input=content, capture_output=True,
            timeout=EXTRACTION_SECONDS, check=True,
        )
        return PDFExtraction.model_validate_json(process.stdout)
    except subprocess.TimeoutExpired:
        return PDFExtraction(error="EXTRACTION_TIMEOUT")
    except (OSError, subprocess.CalledProcessError, ValueError):
        return PDFExtraction(error="BACKEND_UNAVAILABLE")


def _ocr_page(content: bytes, index: int) -> str:
    import pymupdf
    import pytesseract

    with pymupdf.open(stream=content, filetype="pdf") as pdf:
        page = pdf[index]
        scale = OCR_DPI / 72
        bounds = (page.rect * pymupdf.Matrix(scale, scale)).irect
        if bounds.width * bounds.height > MAX_PIXELS or max(bounds.width, bounds.height) > 10_000:
            raise OverflowError("Rendered page too large")
        image = page.get_pixmap(dpi=OCR_DPI, colorspace=pymupdf.csGRAY).pil_image()

    if os.getenv("TESSERACT_CMD"):
        pytesseract.pytesseract.tesseract_cmd = os.environ["TESSERACT_CMD"]
    try:
        # Local Sauvola thresholding preserves faint digits and decimal separators
        # on noisy scans without a second OCR pass.
        return pytesseract.image_to_string(
            image, lang=os.getenv("OCR_LANGUAGE", "eng"),
            config=f"--dpi {OCR_DPI} -c thresholding_method=2", timeout=8,
        ).strip()
    except pytesseract.TesseractNotFoundError as exc:
        raise FileNotFoundError from exc
    except pytesseract.TesseractError as exc:
        raise OSError from exc
    except RuntimeError as exc:
        raise TimeoutError from exc


def _has_large_image(content: bytes, index: int) -> bool:
    # A digital heading can sit on top of a scan. OCR the whole page once,
    # rather than concatenating overlapping digital and OCR line amounts.
    import pymupdf

    with pymupdf.open(stream=content, filetype="pdf") as pdf:
        page = pdf[index]
        return any((pymupdf.Rect(image["bbox"]) & page.rect).get_area() >= page.rect.get_area() / 2
                   for image in page.get_image_info())


def _usable(text: str) -> bool:
    return "\x00" not in text and "\ufffd" not in text and any(char.isalnum() for char in text)


def _extract_pages(content: bytes) -> PDFExtraction:
    count = 0
    try:
        reader = PdfReader(BytesIO(content), strict=True)
        if reader.is_encrypted:
            return PDFExtraction(error="ENCRYPTED_PDF")
        count = len(reader.pages)
        if count > MAX_PAGES:
            return PDFExtraction(page_count=count, error="PDF_LIMIT_EXCEEDED")
        pages = []
        ocr_pages = 0
        for index, page in enumerate(reader.pages):
            text = (page.extract_text() or "").strip()
            resources = page.get("/Resources")
            has_objects = resources and "/XObject" in resources.get_object()
            if not _usable(text) or (has_objects and _has_large_image(content, index)):
                text = _ocr_page(content, index)
                ocr_pages += 1
            if not _usable(text):
                return PDFExtraction(page_count=count, error="EMPTY_TEXT")
            if count > 1:
                text = f"--- Page {index + 1} of {count} ---\n{text}"
            pages.append(text)
            if sum(map(len, pages)) + 2 * (len(pages) - 1) > MAX_TEXT_CHARS:
                return PDFExtraction(page_count=count, error="PDF_LIMIT_EXCEEDED")
    except FileNotFoundError:
        return PDFExtraction(page_count=count, error="OCR_UNAVAILABLE")
    except TimeoutError:
        return PDFExtraction(page_count=count, error="EXTRACTION_TIMEOUT")
    except OSError:
        return PDFExtraction(page_count=count, error="OCR_FAILED")
    except OverflowError:
        return PDFExtraction(page_count=count, error="PDF_LIMIT_EXCEEDED")
    except (PyPdfError, ValueError, RuntimeError, KeyError, IndexError, TypeError):
        return PDFExtraction(page_count=count, error="UNREADABLE_PDF")
    if not pages:
        return PDFExtraction(error="EMPTY_TEXT")
    method = "digital"
    if ocr_pages:
        method = "ocr" if ocr_pages == count else "mixed"
    return PDFExtraction(text="\n\n".join(pages), page_count=count, extraction_method=method)


if __name__ == "__main__":
    result = _extract_pages(sys.stdin.buffer.read(MAX_PDF_BYTES + 1))
    sys.stdout.buffer.write(result.model_dump_json().encode("utf-8"))
