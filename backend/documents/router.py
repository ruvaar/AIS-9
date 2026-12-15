import os
from pathlib import Path
import re

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import FileResponse
from psycopg import Connection

from backend.db import get_connection

DEFAULT_STORAGE_DIR = Path(__file__).resolve().parents[2] / "data/repair_estimates"

router = APIRouter(prefix="/documents", tags=["documents"])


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
    document = connection.execute(
        "SELECT original_filename, storage_key, content_type "
        "FROM documents.repair_estimates WHERE document_id = %s AND claim_id = %s",
        (document_id, claim_id),
    ).fetchone()
    if document is None:
        raise HTTPException(status_code=404, detail="Document not found")

    storage_key = document["storage_key"]
    # Keys are system-assigned plain PDF names, never customer filenames or paths.
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*\.pdf", storage_key):
        raise HTTPException(status_code=404, detail="Document content not found")
    storage_dir = Path(os.getenv("DOCUMENT_STORAGE_DIR", str(DEFAULT_STORAGE_DIR))).resolve()
    path = (storage_dir / storage_key).resolve()
    # Resolving before containment checks also rejects symlinks outside storage.
    if path.parent != storage_dir or not path.is_file():
        raise HTTPException(status_code=404, detail="Document content not found")
    return FileResponse(
        path, media_type=document["content_type"], filename=document["original_filename"]
    )
