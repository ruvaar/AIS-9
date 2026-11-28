"""Check live backend -> MCP/PDF retrieval -> Intake Agent with real model calls.

Start the backend and MCP separately with DATA_MODE=live before running this.
"""

import asyncio
import json
import os
from pathlib import Path
import sys

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from agents.intake_agent.agent import run_intake_agent
from agents.intake_agent.schemas import IntakeResult
from mcp_server.data_source import POLICY_TERMS_PDF, read_pdf_clauses
from mcp_server.schemas import PolicyDetails, PolicyTermsSearchResult


def incident_text(claim):
    return f"Incident date: {claim['incident_date']}. {claim['incident_description']}"


async def check_mcp(claim):
    base = os.getenv("BACKEND_BASE_URL", "http://localhost:8001").rstrip("/")
    response = httpx.get(f"{base}/policies/{claim['policy_id']}", timeout=10)
    response.raise_for_status()
    backend_policy = response.json()
    source = {clause["article"]: clause for clause in read_pdf_clauses(POLICY_TERMS_PDF)}
    url = os.getenv("MCP_SERVER_URL", "http://localhost:8000/mcp")
    async with (
        httpx.AsyncClient(timeout=60, follow_redirects=True) as client,
        streamable_http_client(url, http_client=client) as (read, write, _),
    ):
        async with ClientSession(read, write) as session:
            await session.initialize()
            tools = (await session.list_tools()).tools
            assert {tool.name for tool in tools} == {"get_policy_details", "search_policy_terms"}
            assert all(tool.annotations.readOnlyHint and not tool.annotations.destructiveHint for tool in tools)

            result = await session.call_tool("get_policy_details", {"policy_id": claim["policy_id"]})
            assert not result.isError, "MCP backend policy lookup failed"
            policy = PolicyDetails.model_validate(result.structuredContent)
            assert policy.found, "Backend seed policy missing; check MCP DATA_MODE=live"
            assert policy.model_dump(mode="json", exclude={"found"}) == backend_policy

            result = await session.call_tool("search_policy_terms", {
                "query": incident_text(claim), "coverage_type": policy.coverage_type, "top_k": 4,
            })
            assert not result.isError, "MCP PDF retrieval failed; check PDF and embedding settings"
            terms = PolicyTermsSearchResult.model_validate(result.structuredContent)
            assert terms.matches, "No PDF terms retrieved"
            for match in terms.matches:
                original = source[match.article]
                assert match.clause_id == original["clause_id"]
                assert match.text == original["text"], "MCP returned terms that differ from the supplied PDF"
            expected = {f"Article {number}" for number in claim["expected"]["relevant_articles"]}
            assert expected.issubset({match.article for match in terms.matches}), "Expected PDF articles not retrieved"
    print("PASS: live backend policy, MCP tool boundary and exact PDF clause retrieval")


def main():
    if os.getenv("DATA_MODE", "mock") != "live":
        raise SystemExit("Set DATA_MODE=live in .env and restart MCP before running this check.")
    claims = {claim["claim_id"]: claim for claim in json.loads(
        (ROOT / "data/sample_claims.json").read_text(encoding="utf-8")
    )}
    asyncio.run(check_mcp(claims["C002"]))
    articles = {clause["article"] for clause in read_pdf_clauses(POLICY_TERMS_PDF)}
    for claim_id in ("C002", "C007"):
        claim = claims[claim_id]
        result = IntakeResult.model_validate(run_intake_agent(
            claim["claim_id"], claim["policy_id"], incident_text(claim)
        ))
        assert result.error is None, f"{claim_id}: {result.error}"
        assert result.covered == claim["expected"]["covered"], f"{claim_id}: {result.model_dump()}"
        assert result.cited_articles and set(result.cited_articles).issubset(articles)
        expected = {f"Article {number}" for number in claim["expected"]["relevant_articles"]}
        assert expected.issubset(set(result.cited_articles)), f"{claim_id}: missing expected citation"
        print(f"PASS: {claim_id}, covered={result.covered}, citations={result.cited_articles}")
    print("PASS: live policy/intake checks completed; Camunda and the remaining workflow stages are separate.")


if __name__ == "__main__":
    main()
