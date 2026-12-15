
import asyncio
from unittest.mock import Mock

import pytest
from mcp.server.fastmcp.exceptions import ToolError

from mcp_server import server


def test_mcp_tool_schemas_and_read_only_boundaries():
    tools = {tool.name: tool for tool in asyncio.run(server.mcp.list_tools())}
    assert set(tools) == {"get_policy_details", "search_policy_terms", "get_claim_history", "check_duplicate_estimate"}
    assert all(tool.annotations.readOnlyHint for tool in tools.values())
    assert all(not tool.annotations.destructiveHint for tool in tools.values())
    assert all(tool.outputSchema for tool in tools.values())
    assert tools["get_policy_details"].inputSchema["required"] == ["policy_id"]
    assert tools["search_policy_terms"].inputSchema["required"] == ["query"]
    assert tools["search_policy_terms"].inputSchema["properties"]["top_k"]["minimum"] == 1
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


@pytest.mark.parametrize("name", ["execute_payment", "create_claim", "send_notification", "update_claim_decision"])
def test_unexposed_write_tools_are_rejected(name):
    with pytest.raises(ToolError, match="Unknown tool"):
        asyncio.run(server.mcp.call_tool(name, {"claim_id": "C001", "amount": 5000}))


def test_invalid_tool_input_fails_before_backend_lookup(monkeypatch):
    lookup = Mock()
    monkeypatch.setattr(server, "fetch_policy", lookup)
    with pytest.raises(ToolError):
        asyncio.run(server.mcp.call_tool("get_policy_details", {"policy_id": ""}))
    lookup.assert_not_called()


def test_mcp_claim_history(monkeypatch):
    lookup = Mock(return_value={
        "policy_id": "POL002", "claims": [],
        "count_last_6_months": 0, "count_last_12_months": 0,
    })
    monkeypatch.setattr(server, "fetch_claim_history", lookup)
    asyncio.run(server.mcp.call_tool("get_claim_history", {"policy_id": "POL002"}))
    lookup.assert_called_once_with("POL002")


def test_mcp_duplicate_estimate(monkeypatch):
    lookup = Mock(return_value={
        "is_duplicate": True, "matching_claim_ids": ["H005"],
    })
    monkeypatch.setattr(server, "fetch_duplicate_estimate", lookup)
    asyncio.run(server.mcp.call_tool("check_duplicate_estimate", {
        "claim_id": "C999", "estimate_hash": "e" * 64,
    }))
    lookup.assert_called_once_with("C999", "e" * 64)
