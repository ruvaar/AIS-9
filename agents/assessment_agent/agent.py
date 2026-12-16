import asyncio
import json
import logging
import os
from time import perf_counter, sleep

import httpx
from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.outputs import LLMResult
from langgraph.graph import END, START, StateGraph
from langgraph.runtime import Runtime
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from openai import APIConnectionError, APIStatusError
from pydantic import ValidationError

from agents.config import get_llm
from agents.assessment_agent.prompts import SYSTEM_RULES
from agents.assessment_agent.schemas import AssessmentState, ExtractedEstimate
from agents.assessment_agent.validation import validate_result
from agents.trace_log import log_agent_run
from mcp_server.schemas import EstimateTextResult

logger = logging.getLogger(__name__)


def failure(error, technical=False, retryable=False):
    return {"assessment_error": error,
            "assessment_failure_type": "technical" if technical else "document",
            "assessment_retryable": retryable}


class AssessmentMetrics(BaseCallbackHandler):
    def __init__(self):
        self.tool_calls = 0
        self.input_tokens: int | None = None
        self.output_tokens: int | None = None

    def on_llm_end(self, response: LLMResult, **kwargs) -> None:
        # Prefer provider counts when available: ChatOpenAI may default a missing
        # prompt or completion count to zero in its normalized usage metadata.
        provider_usage = (response.llm_output or {}).get("token_usage") or {}
        if provider_usage:
            counts = provider_usage.get("prompt_tokens"), provider_usage.get("completion_tokens")
        else:
            if not response.generations or not response.generations[0]:
                return
            message = getattr(response.generations[0][0], "message", None)
            usage = getattr(message, "usage_metadata", None) or {}
            counts = usage.get("input_tokens"), usage.get("output_tokens")
        input_count, output_count = counts
        if type(input_count) is int and input_count >= 0:
            self.input_tokens = (self.input_tokens or 0) + input_count
        if type(output_count) is int and output_count >= 0:
            self.output_tokens = (self.output_tokens or 0) + output_count


async def fetch_document(state: AssessmentState, runtime: Runtime[AssessmentMetrics]) -> dict:
    if not all(isinstance(state.get(key), str) and state[key].strip()
               for key in ("claim_id", "document_id")):
        return failure("invalid_assessment_input")
    try:
        url = os.getenv("MCP_SERVER_URL", "http://localhost:8000/mcp")
        async with (
            httpx.AsyncClient(timeout=30, follow_redirects=True) as client,
            streamable_http_client(url, http_client=client) as (read, write, _),
        ):
            async with ClientSession(read, write) as session:
                await session.initialize()
                runtime.context.tool_calls += 1
                response = await session.call_tool("get_estimate_text", {
                    "claim_id": state["claim_id"], "document_id": state["document_id"],
                })
                if response.isError:
                    return failure("document_tool_failed", technical=True)
                document = EstimateTextResult.model_validate(response.structuredContent)
                if (document.claim_id, document.document_id) != (state["claim_id"], state["document_id"]):
                    return failure("document_identity_mismatch", technical=True)
                if document.error:
                    technical = document.retryable or document.error in ("BACKEND_UNAVAILABLE", "BACKEND_ERROR")
                    return failure(document.error, technical, technical and document.retryable)
                if not document.found or not document.readable or not document.text.strip() or document.page_count < 1:
                    return failure("empty_document")
                return {"document_text": document.text, "extraction_method": document.extraction_method}
    except ValidationError:
        return failure("invalid_document_tool_response", technical=True)
    except Exception:
        return failure("mcp_document_failed", technical=True, retryable=True)


def extract_estimate(state: AssessmentState, runtime: Runtime[AssessmentMetrics]) -> dict:
    if state.get("assessment_error"):
        return {}
    context = json.dumps({key: state[key] for key in ("claim_id", "document_id", "document_text")})
    # Send the JSON schema, then validate locally so the model callback receives
    # usage even if the response fails structured parsing.
    try:
        extractor = get_llm().with_structured_output(ExtractedEstimate.model_json_schema(), strict=True)
    except Exception:
        return failure("assessment_extraction_failed", technical=True)
    retryable = False
    for attempt in range(3):
        try:
            estimate = extractor.invoke([
                ("system", SYSTEM_RULES), ("human", context),
            ], config={"callbacks": [runtime.context]})
            return {"estimate": ExtractedEstimate.model_validate(estimate),
                    "assessment_had_retry": attempt > 0}
        except Exception as exc:
            # Never log the prompt, document, model response or provider credentials.
            logger.warning("Assessment extraction attempt %d failed: %s (status %s)",
                           attempt + 1, type(exc).__name__, getattr(exc, "status_code", None))
            retryable = isinstance(exc, (APIConnectionError, httpx.TransportError))
            if isinstance(exc, APIStatusError):
                retryable = exc.status_code in (408, 409, 429) or exc.status_code >= 500
                if not retryable:
                    break  # Authentication and invalid requests won't improve on repetition.
                if attempt < 2:
                    sleep((5 if exc.status_code == 429 else 1) * 2**attempt)
    return failure("assessment_extraction_failed", technical=True, retryable=retryable)


builder = StateGraph(AssessmentState, context_schema=AssessmentMetrics)
builder.add_node("fetch_document", fetch_document)
builder.add_node("extract_estimate", extract_estimate)
builder.add_node("validate_result", validate_result)
builder.add_edge(START, "fetch_document")
builder.add_edge("fetch_document", "extract_estimate")
builder.add_edge("extract_estimate", "validate_result")
builder.add_edge("validate_result", END)
assessment_graph = builder.compile()


def run_assessment_agent(claim_id: str, document_id: str) -> dict:
    started = perf_counter()
    metrics = AssessmentMetrics()
    state: AssessmentState = {"claim_id": claim_id, "document_id": document_id}
    try:
        output = asyncio.run(assessment_graph.ainvoke(state, context=metrics))
        result = output["result"]
    except Exception:
        result = validate_result(state | failure("assessment_execution_failed", technical=True))["result"]
    log_agent_run("assessment", claim_id, round((perf_counter() - started) * 1000, 3), {
        "total_eur": result.total_eur,
        "validation_passed": result.validation_passed,
        "assessment_needs_review": result.assessment_needs_review,
        "tool_calls": metrics.tool_calls,
        "input_tokens": metrics.input_tokens,
        "output_tokens": metrics.output_tokens,
        "outcome": f"{result.assessment_failure_type}_failure" if result.assessment_failure_type else "success",
        "extraction_method": result.extraction_method,
    }, result.assessment_error)
    return result.model_dump(mode="json")
