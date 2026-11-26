from typing import Annotated

from mcp.server.fastmcp import FastMCP
from mcp.types import ToolAnnotations
from pydantic import Field

from mcp_server.data_source import fetch_policy, search_terms
from mcp_server.schemas import PolicyDetails, PolicyTermsSearchResult


mcp = FastMCP(
    "Car Insurance Context",
    host="127.0.0.1",
    port=8000,
    stateless_http=True,
    json_response=True,
)
READ_ONLY = ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=True)


@mcp.tool(annotations=READ_ONLY)
def get_policy_details(policy_id: Annotated[str, Field(min_length=1)]) -> PolicyDetails:
    """Look up policy details without modifying the policy."""
    policy = fetch_policy(policy_id)
    if policy is None:
        return PolicyDetails(found=False, policy_id=policy_id)
    return PolicyDetails(found=True, **policy)


@mcp.tool(annotations=READ_ONLY)
def search_policy_terms(
    query: Annotated[str, Field(min_length=1)],
    coverage_type: str | None = None,
    top_k: Annotated[int, Field(ge=1)] = 4,
) -> PolicyTermsSearchResult:
    """Retrieve relevant policy clauses without modifying policy terms."""
    return PolicyTermsSearchResult(matches=search_terms(query, coverage_type, top_k))


if __name__ == "__main__":
    mcp.run(transport="streamable-http")
