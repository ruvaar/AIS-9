"""Invoke the live MCP tool without an agent, LLM or embeddings.

Requires a submitted document, backend and existing MCP server to be running.
Run: python scripts/verify_repair_estimate.py CLAIM_ID DOCUMENT_ID
Check a mismatch: add --expect-error DOCUMENT_UNAVAILABLE with another claim.
"""

import argparse
import asyncio
import os
from pathlib import Path
import sys

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from dotenv import load_dotenv
from mcp_server.schemas import EstimateTextResult


async def verify(claim_id, document_id, expected_error):
    url = os.getenv("MCP_SERVER_URL", "http://localhost:8000/mcp")
    async with (
        httpx.AsyncClient(timeout=30, follow_redirects=True) as client,
        streamable_http_client(url, http_client=client) as (read, write, _),
    ):
        async with ClientSession(read, write) as session:
            await session.initialize()
            response = await session.call_tool("get_estimate_text", {
                "claim_id": claim_id, "document_id": document_id,
            })
            assert not response.isError, response.content
            result = EstimateTextResult.model_validate(response.structuredContent)
            print(result.model_dump_json(indent=2))
            assert result.claim_id == claim_id and result.document_id == document_id
            assert result.error == expected_error, f"Unexpected tool result: {result.error}"
            if expected_error is None:
                assert result.found and result.readable and result.page_count > 0 and result.text.strip()
                assert result.extraction_method in ("digital", "ocr", "mixed")
            print("PASS: live get_estimate_text MCP call")


if __name__ == "__main__":
    load_dotenv(Path(__file__).resolve().parents[1] / ".env")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("claim_id")
    parser.add_argument("document_id")
    parser.add_argument("--expect-error")
    args = parser.parse_args()
    asyncio.run(verify(args.claim_id, args.document_id, args.expect_error))
