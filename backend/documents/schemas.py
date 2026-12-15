from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class DocumentUploadResult(BaseModel):
    claim_id: str
    document_id: str
    sha256_hash: str


class DocumentMetadata(BaseModel):
    claim_id: str
    document_id: str
    original_filename: str
    storage_key: str
    content_type: Literal["application/pdf"]
    created_at: datetime
    sha256_hash: str | None = Field(pattern=r"^[a-f0-9]{64}$")
    page_count: int | None = Field(ge=0)
