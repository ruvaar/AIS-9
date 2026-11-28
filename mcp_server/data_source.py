import json
import math
import os
import re
from functools import lru_cache
from pathlib import Path
from urllib.parse import quote

import httpx

from agents.config import get_embeddings


MOCK_DIR = Path(__file__).resolve().parent / "mock_data"


def fetch_policy(policy_id: str) -> dict | None:
    mode = os.getenv("DATA_MODE", "mock")
    if mode == "mock":
        policies = json.loads((MOCK_DIR / "policies.json").read_text(encoding="utf-8"))
        return next((policy for policy in policies if policy["policy_id"] == policy_id), None)
    if mode != "live":
        raise ValueError("DATA_MODE must be mock or live.")
    base_url = os.getenv("BACKEND_BASE_URL", "http://localhost:8001").rstrip("/")
    response = httpx.get(f"{base_url}/policies/{quote(policy_id, safe='')}", timeout=10)
    if response.status_code == 404:
        return None
    response.raise_for_status()
    return response.json()


@lru_cache(maxsize=1)
def _mock_index() -> tuple[list[dict], list[list[float]]]:
    clauses = []
    title = ""
    for line in (MOCK_DIR / "policy_terms.txt").read_text(encoding="utf-8").splitlines():
        if line.startswith("Article "):
            title = line
        elif re.match(r"^\d+\.\d+\s", line):
            clause_id = line.split(" ", 1)[0]
            clauses.append({
                "article": title.split(" - ", 1)[0],
                "clause_id": clause_id,
                "text": f"{title}: {line}",
            })
    vectors = get_embeddings().embed_documents([clause["text"] for clause in clauses])
    return clauses, vectors


def _cosine(left: list[float], right: list[float]) -> float:
    dot = sum(a * b for a, b in zip(left, right, strict=True))
    magnitude = math.sqrt(sum(a * a for a in left) * sum(b * b for b in right))
    return max(-1.0, min(1.0, dot / magnitude)) if magnitude else 0.0


def search_terms(query: str, coverage_type: str | None = None, top_k: int = 4) -> list[dict]:
    if not query.strip() or top_k < 1:
        raise ValueError("Provide a nonblank query and a positive top_k.")
    mode = os.getenv("DATA_MODE", "mock")
    if mode == "live":
        base_url = os.getenv("BACKEND_BASE_URL", "http://localhost:8001").rstrip("/")
        response = httpx.post(
            f"{base_url}/policies/terms/search",
            json={"query": query, "coverage_type": coverage_type, "top_k": top_k},
            timeout=10,
        )
        response.raise_for_status()
        return response.json()["matches"]
    if mode != "mock":
        raise ValueError("DATA_MODE must be mock or live.")
    clauses, vectors = _mock_index()
    query_vector = get_embeddings().embed_query(query)
    matches = []
    for clause, vector in zip(clauses, vectors, strict=True):
        title = clause["text"].split(":", 1)[0]
        specific = "(CASCO)" in title or "(LIABILITY)" in title
        if coverage_type and specific and f"({coverage_type.upper()})" not in title:
            continue
        matches.append({**clause, "score": _cosine(query_vector, vector)})
    return sorted(matches, key=lambda match: match["score"], reverse=True)[:top_k]
