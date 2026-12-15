import math
import os
import re
from functools import lru_cache
from io import BytesIO
from pathlib import Path
from urllib.parse import quote

import httpx
from pypdf import PdfReader
from pypdf.errors import PyPdfError

from agents.config import get_embeddings
from backend.documents.schemas import DocumentMetadata
from mcp_server.schemas import EstimateTextResult


POLICY_TERMS_PDF = Path(__file__).resolve().parents[1] / "data" / "insurance_terms.pdf"


def read_pdf_clauses(path: Path) -> list[dict]:
    pages = []
    for page in PdfReader(path).pages:
        lines = (page.extract_text() or "").splitlines()
        pages.append("\n".join(
            line for line in lines
            if not re.fullmatch(r"AIS Group 9 - Synthetic Insurance Policy Page \d+", line.strip())
        ))
    text = "\n".join(pages)
    headings = list(re.finditer(r"^Article (\d+)\s*[-–—]\s*(.+)$", text, re.MULTILINE))
    if not headings:
        raise ValueError("The policy PDF contains no numbered articles.")

    clauses = []
    seen = set()
    for index, heading in enumerate(headings):
        number, title = heading.groups()
        if number in seen:
            raise ValueError(f"Duplicate policy article: {number}")
        seen.add(number)
        end = headings[index + 1].start() if index + 1 < len(headings) else len(text)
        body = " ".join(text[heading.end():end].split())
        if not body:
            raise ValueError(f"Policy Article {number} contains no text.")
        clauses.append({
            "article": f"Article {number}",
            "clause_id": number,
            "text": f"Article {number} - {title.strip()}: {body}",
        })
    return clauses


@lru_cache(maxsize=1)
def _pdf_index() -> tuple[list[dict], list[list[float]]]:
    clauses = read_pdf_clauses(POLICY_TERMS_PDF)
    vectors = get_embeddings().embed_documents([clause["text"] for clause in clauses])
    if len(vectors) != len(clauses):
        raise ValueError("Embedding count does not match the policy articles.")
    return clauses, vectors


def fetch_policy(policy_id: str) -> dict | None:
    base_url = os.getenv("BACKEND_BASE_URL", "http://localhost:8001").rstrip("/")
    response = httpx.get(f"{base_url}/policies/{quote(policy_id, safe='')}", timeout=10)
    if response.status_code == 404:
        return None
    response.raise_for_status()
    return response.json()


def fetch_claim_document_meta(claim_id: str, document_id: str) -> DocumentMetadata:
    base_url = os.getenv("BACKEND_BASE_URL", "http://localhost:8001").rstrip("/")
    response = httpx.get(
        f"{base_url}/documents/{quote(claim_id, safe='')}/meta",
        params={"document_id": document_id}, timeout=10,
    )
    if response.status_code == 404:
        raise ValueError("Document not found for this claim")
    response.raise_for_status()
    metadata = DocumentMetadata.model_validate(response.json())
    if (metadata.claim_id, metadata.document_id) != (claim_id, document_id):
        raise ValueError("Document metadata identity mismatch")
    return metadata


def fetch_estimate_text(claim_id: str, document_id: str) -> EstimateTextResult:
    if not claim_id.strip() or not document_id.strip():
        raise ValueError("Provide nonblank claim_id and document_id.")
    result = EstimateTextResult(claim_id=claim_id, document_id=document_id)
    base_url = os.getenv("BACKEND_BASE_URL", "http://localhost:8001").rstrip("/")
    try:
        response = httpx.get(
            f"{base_url}/documents/{quote(document_id, safe='')}/content",
            params={"claim_id": claim_id}, timeout=10,
        )
    except httpx.RequestError:
        return result.model_copy(update={"error": "BACKEND_UNAVAILABLE", "retryable": True})
    # Backend owns claim association; its 404 covers missing, mismatched and unavailable files.
    if response.status_code == 404:
        return result.model_copy(update={"error": "DOCUMENT_UNAVAILABLE"})
    if response.status_code in (408, 429) or response.status_code >= 500:
        return result.model_copy(update={"error": "BACKEND_UNAVAILABLE", "retryable": True})
    if response.status_code != 200:
        return result.model_copy(update={"error": "BACKEND_ERROR"})
    if response.headers.get("content-type", "").split(";")[0].strip().lower() != "application/pdf":
        return result.model_copy(update={"error": "INVALID_CONTENT_TYPE"})
    try:
        reader = PdfReader(BytesIO(response.content), strict=True)
        if reader.is_encrypted:
            return result.model_copy(update={"error": "UNREADABLE_PDF"})
        page_count = len(reader.pages)
        pages = [(page.extract_text() or "").strip() for page in reader.pages]
        text = "\n\n".join(pages)
    except (PyPdfError, ValueError, OSError, NotImplementedError):
        return result.model_copy(update={"error": "UNREADABLE_PDF"})
    # Do not silently assess partial text when a page may contain scanned financial data.
    if not pages or any(not page for page in pages):
        return result.model_copy(update={"page_count": page_count, "error": "EMPTY_TEXT"})
    return result.model_copy(update={"page_count": page_count, "text": text})


def _cosine(left: list[float], right: list[float]) -> float:
    dot = sum(a * b for a, b in zip(left, right, strict=True))
    magnitude = math.sqrt(sum(a * a for a in left) * sum(b * b for b in right))
    return max(-1.0, min(1.0, dot / magnitude)) if magnitude else 0.0


def search_terms(query: str, coverage_type: str | None = None, top_k: int = 4) -> list[dict]:
    if not query.strip() or top_k < 1:
        raise ValueError("Provide a nonblank query and a positive top_k.")
    # The supplied PDF covers damage to the insured vehicle (CASCO).
    if coverage_type and coverage_type.upper() != "CASCO":
        return []
    clauses, vectors = _pdf_index()
    query_vector = get_embeddings().embed_query(query)
    matches = []
    for clause, vector in zip(clauses, vectors, strict=True):
        matches.append({**clause, "score": _cosine(query_vector, vector)})
    return sorted(matches, key=lambda match: match["score"], reverse=True)[:top_k]
