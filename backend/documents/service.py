"""Storage and persistence for submitted repair estimates. Retrieval is read-only."""
from contextlib import contextmanager
from hashlib import sha256
import logging
import os
from pathlib import Path
import re
from uuid import uuid4

from psycopg import Connection

from backend.documents.extraction import MAX_PDF_BYTES, extract_pdf
from backend.documents.schemas import DocumentUploadResult, PDFExtraction

DEFAULT_STORAGE_DIR = Path(__file__).resolve().parents[2] / "data/uploads"
logger = logging.getLogger(__name__)


def storage_dir() -> Path:
    return Path(os.getenv("DOCUMENT_STORAGE_DIR", str(DEFAULT_STORAGE_DIR))).resolve()


def find_document(connection: Connection, claim_id: str, document_id: str) -> dict:
    document = connection.execute(
        "SELECT claim_id, document_id, original_filename, storage_key, content_type, "
        "created_at, sha256_hash, page_count, extracted_text, extraction_method "
        "FROM documents.repair_estimates WHERE document_id = %s AND claim_id = %s",
        (document_id, claim_id),
    ).fetchone()
    if document is None:
        raise FileNotFoundError("Document not found")
    return document


def store_document(connection: Connection, claim_id: str, filename: str, content: bytes) -> DocumentUploadResult:
    with document_transaction(connection, claim_id, filename, content) as document:
        return document


@contextmanager
def document_transaction(connection: Connection, claim_id: str, filename: str, content: bytes):
    document_id = f"upload-{uuid4().hex}"
    storage_key = f"{document_id}.pdf"
    path = storage_dir() / storage_key
    created = False
    committed = False
    try:
        digest = sha256(content).hexdigest()
        extraction = extract_pdf(content)

        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("xb") as stored:
            created = True
            stored.write(content)

        with connection.transaction():
            connection.execute(
                "INSERT INTO documents.repair_estimates "
                "(document_id, claim_id, original_filename, storage_key, content_type, sha256_hash, "
                "extracted_text, page_count, extraction_method) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)",
                (document_id, claim_id, filename, storage_key, "application/pdf", digest,
                 extraction.text or None, extraction.page_count or None, extraction.extraction_method),
            )
            yield DocumentUploadResult(claim_id=claim_id, document_id=document_id, sha256_hash=digest)
        committed = True
    finally:
        if created and not committed:
            try:
                path.unlink(missing_ok=True)
            except OSError:
                logger.exception("Could not remove failed upload %s", document_id)


def document_path(storage_key: str) -> Path:
    # Keys are system-assigned plain PDF names, never customer filenames or paths.
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*\.pdf", storage_key):
        raise FileNotFoundError("Document content not found")
    root = storage_dir()
    path = root / storage_key
    if path.is_symlink() or not path.is_file() or path.resolve().parent != root:
        raise FileNotFoundError("Document content not found")
    return path


def read_content(document: dict) -> bytes:
    path = document_path(document["storage_key"])
    with path.open("rb") as stored:
        content = stored.read(MAX_PDF_BYTES + 1)
    if len(content) > MAX_PDF_BYTES:
        raise ValueError("PDF_LIMIT_EXCEEDED")
    if document.get("sha256_hash") and sha256(content).hexdigest() != document["sha256_hash"]:
        raise ValueError("UNREADABLE_PDF")
    return content


def read_extraction(document: dict) -> PDFExtraction:
    try:
        content = read_content(document)
    except ValueError as exc:
        return PDFExtraction(error=str(exc))
    if document.get("extracted_text") and document.get("page_count") and document.get("extraction_method"):
        return PDFExtraction(
            text=document["extracted_text"], page_count=document["page_count"],
            extraction_method=document["extraction_method"],
        )
    return extract_pdf(content)
