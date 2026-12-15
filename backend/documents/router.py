from hashlib import sha256
import logging
import os
from pathlib import Path
import re
from typing import Annotated
from uuid import uuid4

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse
from psycopg import Connection

from backend.db import get_connection
from backend.documents.schemas import DocumentMetadata, DocumentUploadResult

DEFAULT_STORAGE_DIR = Path(__file__).resolve().parents[2] / "data/repair_estimates"
DEFAULT_UPLOAD_DIR = DEFAULT_STORAGE_DIR.with_name("uploads")
MAX_UPLOAD_BYTES = 10 * 1024 * 1024
logger = logging.getLogger(__name__)

router = APIRouter(prefix="/documents", tags=["documents"])


def _find_document(connection: Connection, claim_id: str, document_id: str) -> dict:
    document = connection.execute(
        "SELECT claim_id, document_id, original_filename, storage_key, content_type, "
        "created_at, sha256_hash, page_count "
        "FROM documents.repair_estimates WHERE document_id = %s AND claim_id = %s",
        (document_id, claim_id),
    ).fetchone()
    if document is None:
        raise HTTPException(status_code=404, detail="Document not found")
    return document


@router.post("/upload", status_code=201, response_model=DocumentUploadResult)
def upload_document(
    claim_id: Annotated[str, Form(min_length=1, max_length=128, pattern=r"\S")],
    file: Annotated[UploadFile, File()],
    connection: Connection = Depends(get_connection),
):
    """Store the original bytes; readability is checked later by Assessment."""
    filename = file.filename or ""
    if file.content_type != "application/pdf" or not filename.lower().endswith(".pdf"):
        raise HTTPException(status_code=415, detail="Upload must be a PDF")
    if len(filename) > 255 or any(ord(char) < 32 or ord(char) == 127 for char in filename):
        raise HTTPException(status_code=400, detail="Invalid PDF filename")
    if "\x00" in claim_id:
        raise HTTPException(status_code=422, detail="Invalid claim ID")
    if file.size is not None and file.size > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="PDF exceeds the upload size limit")

    document_id = f"upload-{uuid4().hex}"
    storage_key = f"{document_id}.pdf"
    path = Path(os.getenv("DOCUMENT_UPLOAD_DIR", str(DEFAULT_UPLOAD_DIR))) / storage_key
    created = False
    committed = False
    try:
        content = file.file.read(MAX_UPLOAD_BYTES + 1)
        if not content:
            raise HTTPException(status_code=400, detail="PDF is empty")
        if len(content) > MAX_UPLOAD_BYTES:
            raise HTTPException(status_code=413, detail="PDF exceeds the upload size limit")
        digest = sha256(content).hexdigest()

        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("xb") as stored:
            created = True
            stored.write(content)

        # Commit before returning so an insertion or commit failure cleans up the file.
        with connection.transaction():
            connection.execute(
                "INSERT INTO documents.repair_estimates "
                "(document_id, claim_id, original_filename, storage_key, content_type, sha256_hash) "
                "VALUES (%s, %s, %s, %s, %s, %s)",
                (document_id, claim_id, filename, storage_key, "application/pdf", digest),
            )
        committed = True
    except OSError as exc:
        raise HTTPException(status_code=503, detail="Document storage unavailable") from exc
    finally:
        if created and not committed:
            try:
                path.unlink(missing_ok=True)
            except OSError:
                logger.exception("Could not remove failed upload %s", document_id)

    return DocumentUploadResult(claim_id=claim_id, document_id=document_id, sha256_hash=digest)


@router.get("/{claim_id}/meta", response_model=DocumentMetadata, responses={404: {}, 503: {}})
def get_document_metadata(
    claim_id: str,
    document_id: str = Query(..., min_length=1),
    connection: Connection = Depends(get_connection),
):
    return _find_document(connection, claim_id, document_id)


@router.get(
    "/{document_id}/content",
    response_class=FileResponse,
    responses={200: {"content": {"application/pdf": {}}}, 404: {}, 503: {}},
)
def get_document_content(
    document_id: str,
    claim_id: str = Query(..., min_length=1),
    connection: Connection = Depends(get_connection),
):
    """Return a stored PDF only when its metadata belongs to the supplied claim."""
    document = _find_document(connection, claim_id, document_id)
    storage_key = document["storage_key"]
    # Keys are system-assigned plain PDF names, never customer filenames or paths.
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*\.pdf", storage_key):
        raise HTTPException(status_code=404, detail="Document content not found")
    if storage_key.startswith("upload-"):
        storage_dir = Path(os.getenv("DOCUMENT_UPLOAD_DIR", str(DEFAULT_UPLOAD_DIR))).resolve()
    else:
        storage_dir = Path(os.getenv("DOCUMENT_STORAGE_DIR", str(DEFAULT_STORAGE_DIR))).resolve()
    path = (storage_dir / storage_key).resolve()
    # Resolving before containment checks also rejects symlinks outside storage.
    if path.parent != storage_dir or not path.is_file():
        raise HTTPException(status_code=404, detail="Document content not found")
    return FileResponse(
        path, media_type=document["content_type"], filename=document["original_filename"]
    )
