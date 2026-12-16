import asyncio
from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import httpx
import pytest
from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.exceptions import ToolError
from mcp.shared.memory import create_connected_server_and_client_session

from mcp_server import server
from mcp_server.schemas import EstimateTextResult, PolicyDetails, PolicyTermsSearchResult
from scripts import verify_intake, verify_repair_estimate


def test_mcp_tool_schemas_and_read_only_boundaries():
    tools = {tool.name: tool for tool in asyncio.run(server.mcp.list_tools())}
    assert set(tools) == {
        "get_policy_details", "search_policy_terms",
        "get_estimate_text", "get_claim_document_meta",
        "get_claim_history", "check_duplicate_estimate",
    }
    assert all(tool.annotations.readOnlyHint for tool in tools.values())
    assert all(not tool.annotations.destructiveHint for tool in tools.values())
    assert all(tool.annotations.idempotentHint for tool in tools.values())
    assert all(tool.outputSchema for tool in tools.values())
    assert tools["get_policy_details"].inputSchema["required"] == ["policy_id"]
    assert tools["search_policy_terms"].inputSchema["required"] == ["query"]
    assert tools["search_policy_terms"].inputSchema["properties"]["top_k"]["minimum"] == 1
    assert tools["get_estimate_text"].inputSchema["required"] == ["claim_id", "document_id"]
    assert tools["get_claim_document_meta"].inputSchema["required"] == ["claim_id", "document_id"]
    assert "sha256_hash" in tools["get_claim_document_meta"].outputSchema["properties"]
    assert tools["get_claim_history"].inputSchema["required"] == ["policy_id"]
    assert set(tools["check_duplicate_estimate"].inputSchema["required"]) == {"claim_id", "estimate_hash"}


def test_mcp_dispatches_only_the_requested_policy_id(monkeypatch):
    lookup = Mock(return_value={
        "policy_id": "POL001", "status": "active", "coverage_type": "CASCO",
        "valid_from": "2026-01-01", "valid_to": "2026-12-31", "deductible_eur": 250,
    })
    monkeypatch.setattr(server, "fetch_policy", lookup)
    asyncio.run(server.mcp.call_tool("get_policy_details", {"policy_id": "POL001"}))
    lookup.assert_called_once_with("POL001")


@pytest.mark.parametrize("name", ["execute_payment", "create_claim", "send_notification", "get_repair_estimate",
                                  "upload_document", "update_claim_decision"])
def test_unexposed_write_tools_are_rejected(name):
    with pytest.raises(ToolError, match="Unknown tool"):
        asyncio.run(server.mcp.call_tool(name, {"claim_id": "C001", "amount": 5000}))


def test_invalid_tool_input_fails_before_backend_lookup(monkeypatch):
    lookup = Mock()
    monkeypatch.setattr(server, "fetch_policy", lookup)
    with pytest.raises(ToolError):
        asyncio.run(server.mcp.call_tool("get_policy_details", {"policy_id": ""}))
    lookup.assert_not_called()


@pytest.mark.parametrize("verifier", [verify_intake, verify_repair_estimate])
def test_agent_verifier_ignores_unrelated_mcp_tools(monkeypatch, verifier):
    mcp = FastMCP("Agent verification test")
    policy = PolicyDetails(found=True, policy_id="POL001", status="active")
    clause = {"article": "Article 1", "clause_id": "1", "score": 1.0, "text": "Policy clause"}

    def get_policy_details(policy_id: str) -> PolicyDetails:
        assert policy_id == "POL001"
        return policy

    def search_policy_terms(query: str, coverage_type: str | None, top_k: int) -> PolicyTermsSearchResult:
        return PolicyTermsSearchResult(matches=[clause])

    def get_estimate_text(claim_id: str, document_id: str) -> EstimateTextResult:
        return EstimateTextResult(claim_id=claim_id, document_id=document_id, page_count=1, text="Estimate",
                                  found=True, readable=True, extraction_method="digital")

    def unrelated_tool() -> str:
        pytest.fail("Agent verifier must not call the unrelated tool")

    # Intentionally lacks read-only annotations and a structured output schema.
    mcp.add_tool(unrelated_tool, structured_output=False)
    if verifier is verify_intake:
        for fn in (get_policy_details, search_policy_terms):
            mcp.add_tool(fn, annotations=server.READ_ONLY)
        monkeypatch.setattr(verifier.httpx, "get", lambda *args, **kwargs: httpx.Response(
            200, json=policy.model_dump(mode="json", exclude={"found"}),
            request=httpx.Request("GET", "http://backend.test/policies/POL001"),
        ))
        monkeypatch.setattr(verifier, "read_pdf_clauses", lambda path: [clause])
        check = verifier.check_mcp({
            "policy_id": "POL001", "incident_description": "Test claim",
            "expected": {"relevant_articles": [1]},
        })
    else:
        mcp.add_tool(get_estimate_text, annotations=server.READ_ONLY)
        check = verifier.verify("CLAIM", "DOC", None)

    @asynccontextmanager
    async def transport(*args, **kwargs):
        async with create_connected_server_and_client_session(mcp) as session:
            yield session, None, None

    @asynccontextmanager
    async def reuse_initialized_session(session, _write):
        # The in-memory transport has already completed the MCP handshake.
        yield SimpleNamespace(
            initialize=AsyncMock(), list_tools=session.list_tools, call_tool=session.call_tool,
        )

    monkeypatch.setattr(verifier, "streamable_http_client", transport)
    monkeypatch.setattr(verifier, "ClientSession", reuse_initialized_session)
    asyncio.run(check)


def test_central_boundary_rejects_an_extra_tool():
    def unrelated_tool() -> EstimateTextResult:
        pytest.fail("Inventory tests must not invoke tools")

    server.mcp.add_tool(unrelated_tool, annotations=server.READ_ONLY)
    try:
        with pytest.raises(AssertionError, match="unrelated_tool"):
            test_mcp_tool_schemas_and_read_only_boundaries()
    finally:
        server.mcp.remove_tool("unrelated_tool")


@pytest.mark.parametrize("incident_date", [None, "2026-12-10"])
def test_mcp_claim_history(monkeypatch, incident_date):
    response = Mock()
    response.json.return_value = {
        "policy_id": "POL002", "claims": [],
        "count_last_6_months": 0, "count_last_12_months": 0,
    }
    get = Mock(return_value=response)
    monkeypatch.setattr(httpx, "get", get)
    monkeypatch.setenv("BACKEND_BASE_URL", "http://backend:8001")
    params = {"incident_date": incident_date} if incident_date else {}
    asyncio.run(server.mcp.call_tool("get_claim_history", {"policy_id": "POL002", **params}))
    get.assert_called_once_with("http://backend:8001/claims/history/POL002", params=params or None, timeout=10)


def test_mcp_duplicate_estimate(monkeypatch):
    lookup = Mock(return_value={
        "is_duplicate": True, "matching_claim_ids": ["H005"],
    })
    monkeypatch.setattr(server, "fetch_duplicate_estimate", lookup)
    asyncio.run(server.mcp.call_tool("check_duplicate_estimate", {
        "claim_id": "C999", "estimate_hash": "e" * 64,
    }))
    lookup.assert_called_once_with("C999", "e" * 64)
