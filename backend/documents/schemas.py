from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

ExtractionMethod = Literal["digital", "ocr", "mixed"]
ExtractionError = Literal[
    "DOCUMENT_UNAVAILABLE", "UNREADABLE_PDF", "ENCRYPTED_PDF", "EMPTY_TEXT",
    "PDF_LIMIT_EXCEEDED", "OCR_UNAVAILABLE", "OCR_FAILED", "EXTRACTION_TIMEOUT",
    "BACKEND_UNAVAILABLE", "BACKEND_ERROR", "INVALID_CONTENT_TYPE",
]


class PDFExtraction(BaseModel):
    text: str = ""
    page_count: int = Field(default=0, ge=0)
    extraction_method: ExtractionMethod | None = None
    error: ExtractionError | None = None


class DocumentText(PDFExtraction):
    found: bool
    claim_id: str
    document_id: str
    readable: bool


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
