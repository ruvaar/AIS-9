from pathlib import PureWindowsPath
from typing import Annotated
from urllib.parse import quote

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Response, UploadFile
from psycopg import Connection

from backend.db import get_connection
from backend.documents import service
from backend.documents.extraction import MAX_PDF_BYTES, TECHNICAL_ERRORS
from backend.documents.schemas import DocumentMetadata, DocumentText, DocumentUploadResult, PDFExtraction

router = APIRouter(prefix="/documents", tags=["documents"])


@router.post("/upload", status_code=201, response_model=DocumentUploadResult)
def upload_document(
    claim_id: Annotated[str, Form(min_length=1, max_length=128, pattern=r"\S")],
    file: Annotated[UploadFile, File()],
    connection: Connection = Depends(get_connection),
):
    """Keep original bytes even when no complete text can be extracted."""
    try:
        filename, content = read_pdf_upload(claim_id, file)
        return service.store_document(connection, claim_id, filename, content)
    except OSError as exc:
        raise HTTPException(status_code=503, detail="Document storage unavailable") from exc


def read_pdf_upload(claim_id: str, file: UploadFile) -> tuple[str, bytes]:
    filename = file.filename or ""
    if file.content_type != "application/pdf" or not filename.lower().endswith(".pdf"):
        raise HTTPException(status_code=415, detail="Upload must be a PDF")
    if len(filename) > 255 or any(ord(char) < 32 or ord(char) == 127 for char in filename):
        raise HTTPException(status_code=400, detail="Invalid PDF filename")
    # Metadata and text retrieval use the claim ID as one URL path segment.
    if claim_id in (".", "..") or "/" in claim_id or "\x00" in claim_id:
        raise HTTPException(status_code=422, detail="Invalid claim ID")
    if file.size is not None and file.size > MAX_PDF_BYTES:
        raise HTTPException(status_code=413, detail="PDF exceeds the upload size limit")

    content = file.file.read(MAX_PDF_BYTES + 1)
    if not content:
        raise HTTPException(status_code=400, detail="PDF is empty")
    if len(content) > MAX_PDF_BYTES:
        raise HTTPException(status_code=413, detail="PDF exceeds the upload size limit")
    return filename, content


@router.get("/{claim_id}/meta", response_model=DocumentMetadata, responses={404: {}, 503: {}})
def get_document_metadata(
    claim_id: str,
    document_id: str = Query(..., min_length=1),
    connection: Connection = Depends(get_connection),
):
    try:
        return service.find_document(connection, claim_id, document_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get(
    "/{document_id}/content",
    response_class=Response,
    responses={200: {"content": {"application/pdf": {}}}, 404: {}, 409: {}, 503: {}},
)
def get_document_content(
    document_id: str,
    claim_id: str = Query(..., min_length=1),
    connection: Connection = Depends(get_connection),
):
    """Return a stored PDF only when its metadata belongs to the supplied claim."""
    try:
        document = service.find_document(connection, claim_id, document_id)
        content = service.read_content(document)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=409, detail="Document integrity check failed") from exc
    except OSError as exc:
        raise HTTPException(status_code=503, detail="Document storage unavailable") from exc

    filename = PureWindowsPath(document["original_filename"]).name
    encoded = quote(filename, safe="")
    disposition = f'filename="{filename}"' if encoded == filename else f"filename*=utf-8''{encoded}"
    return Response(content, media_type="application/pdf", headers={"Content-Disposition": "attachment; " + disposition})


@router.get("/{claim_id}/text", response_model=DocumentText, responses={404: {}, 503: {}})
def get_document_text(
    claim_id: str, response: Response, document_id: str = Query(..., min_length=1),
    connection: Connection = Depends(get_connection),
):
    """Read cached or freshly extracted text without updating document metadata."""
    try:
        document = service.find_document(connection, claim_id, document_id)
        extraction = service.read_extraction(document)
    except FileNotFoundError:
        response.status_code = 404
        return DocumentText(found=False, claim_id=claim_id, document_id=document_id,
                            readable=False, error="DOCUMENT_UNAVAILABLE")
    except OSError:
        extraction = PDFExtraction(error="BACKEND_UNAVAILABLE")
    if extraction.error in TECHNICAL_ERRORS:
        response.status_code = 503
    return DocumentText(found=True, claim_id=claim_id, document_id=document_id,
                        readable=extraction.error is None, **extraction.model_dump())
