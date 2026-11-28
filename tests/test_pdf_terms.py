from unittest.mock import Mock

import httpx
import pytest
from pypdf import PdfWriter

from mcp_server import data_source
from mcp_server.schemas import PolicyTermsSearchResult


class Embeddings:
    def __init__(self):
        self.documents = []
        self.queries = []

    def embed_documents(self, texts):
        self.documents.append(texts)
        return [[1.0, 0.0] if "Parking Accidents" in text else [0.0, 1.0] for text in texts]

    def embed_query(self, query):
        self.queries.append(query)
        return [1.0, 0.0]


@pytest.fixture
def embeddings(monkeypatch):
    model = Embeddings()
    monkeypatch.setenv("DATA_MODE", "live")
    monkeypatch.setattr(data_source, "get_embeddings", lambda: model)
    data_source._pdf_index.cache_clear()
    data_source._mock_index.cache_clear()
    yield model
    data_source._pdf_index.cache_clear()
    data_source._mock_index.cache_clear()


def test_pdf_preserves_all_article_references_and_exclusions():
    clauses = data_source.read_pdf_clauses(data_source.POLICY_TERMS_PDF)
    assert [clause["article"] for clause in clauses] == [f"Article {n}" for n in range(1, 13)]
    assert [clause["clause_id"] for clause in clauses] == [str(n) for n in range(1, 13)]
    assert "Parking Accidents" in clauses[3]["text"]
    assert "under the influence" in clauses[5]["text"]
    assert "excluded from insurance coverage" in clauses[6]["text"]
    assert "Cosmetic Damage and Wear" in clauses[8]["text"]
    assert "Page 2" not in clauses[5]["text"]
    assert "Synthetic Insurance Policy Page" not in " ".join(c["text"] for c in clauses)


def test_live_search_uses_pdf_and_never_calls_backend_terms(embeddings, monkeypatch):
    backend_post = Mock(side_effect=AssertionError("Terms retrieval must stay inside MCP"))
    monkeypatch.setattr(httpx, "post", backend_post)

    matches = data_source.search_terms("Reversed into a parking pillar", "CASCO", top_k=2)

    assert len(matches) == 2
    assert matches[0]["article"] == "Article 4"
    assert matches[0]["clause_id"] == "4"
    assert matches[0]["score"] == pytest.approx(1.0)
    assert "Accidental damage sustained during parking" in matches[0]["text"]
    PolicyTermsSearchResult(matches=matches)
    assert len(embeddings.documents[0]) == 12
    backend_post.assert_not_called()


def test_pdf_embeddings_are_reused_between_queries(embeddings):
    data_source.search_terms("Parking accident", "CASCO", top_k=1)
    data_source.search_terms("Another parking accident", "casco", top_k=1)
    assert len(embeddings.documents) == 1
    assert len(embeddings.queries) == 2


def test_live_policy_lookup_still_calls_backend(embeddings, monkeypatch):
    policy = {
        "policy_id": "POL002", "status": "active", "coverage_type": "CASCO",
        "valid_from": "2026-01-01", "valid_to": "2026-12-31", "deductible_eur": 150.0,
    }

    def backend(request):
        assert request.method == "GET"
        assert request.url.path == "/policies/POL002"
        return httpx.Response(200, json=policy)

    with httpx.Client(transport=httpx.MockTransport(backend)) as client:
        monkeypatch.setattr(httpx, "get", client.get)
        assert data_source.fetch_policy("POL002") == policy
    assert not embeddings.documents


def test_live_missing_policy_does_not_fall_back_to_mock(embeddings, monkeypatch):
    with httpx.Client(transport=httpx.MockTransport(lambda request: httpx.Response(404))) as client:
        monkeypatch.setattr(httpx, "get", client.get)
        assert data_source.fetch_policy("POL-CASCO-001") is None


def test_live_pdf_is_not_used_for_liability_cover(embeddings):
    assert data_source.search_terms("Own vehicle damage", "LIABILITY") == []
    assert not embeddings.documents
    assert not embeddings.queries


def test_missing_pdf_fails_without_using_mock_terms(embeddings, monkeypatch, tmp_path):
    monkeypatch.setattr(data_source, "POLICY_TERMS_PDF", tmp_path / "missing.pdf")
    with pytest.raises(FileNotFoundError):
        data_source.search_terms("Parking accident", "CASCO")
    assert not embeddings.documents


def test_pdf_without_article_text_fails_before_embeddings(embeddings, monkeypatch, tmp_path):
    path = tmp_path / "blank.pdf"
    writer = PdfWriter()
    writer.add_blank_page(width=100, height=100)
    writer.write(path)
    monkeypatch.setattr(data_source, "POLICY_TERMS_PDF", path)
    with pytest.raises(ValueError, match="no numbered articles"):
        data_source.search_terms("Parking accident", "CASCO")
    assert not embeddings.documents


def test_bad_embedding_count_is_rejected(embeddings, monkeypatch):
    monkeypatch.setattr(embeddings, "embed_documents", lambda texts: [[1.0, 0.0]])
    with pytest.raises(ValueError, match="Embedding count"):
        data_source.search_terms("Parking accident", "CASCO")


def test_mock_mode_keeps_original_text_fixtures(embeddings, monkeypatch):
    monkeypatch.setenv("DATA_MODE", "mock")
    matches = data_source.search_terms("Parking accident", "CASCO", top_k=20)
    assert any(match["clause_id"] == "2.1" for match in matches)
    assert not any("Parking Accidents" in match["text"] for match in matches)
    assert data_source._pdf_index.cache_info().misses == 0


@pytest.mark.parametrize("query,top_k", [("", 4), ("   ", 4), ("Parking", 0)])
def test_invalid_search_fails_before_embeddings(embeddings, query, top_k):
    with pytest.raises(ValueError):
        data_source.search_terms(query, "CASCO", top_k)
    assert not embeddings.documents
    assert not embeddings.queries
