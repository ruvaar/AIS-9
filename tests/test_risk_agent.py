
"""Offline tests for the Risk Agent and its guardrails."""

import asyncio

from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from agents.risk_agent import agent
from agents.risk_agent.schemas import RiskDecision

from mcp_server.schemas import (
    ClaimHistoryResult,
    DuplicateCheckResult,
)
from workers import risk_worker


# --------------------------------------------------
# Test helpers
# --------------------------------------------------

def make_claim(claim_id="H001", days_ago=30):

    created_at = (
        datetime.now(timezone.utc)
        - timedelta(days=days_ago)
    )

    return {
        "claim_id": claim_id,
        "policy_id": "POL001",
        "incident_date": created_at.date(),
        "incident_text": "Minor vehicle damage.",
        "estimate_hash": "a" * 64,
        "total_eur": 750.0,
        "status": "CLOSED",
        "decision": "AUTO_APPROVE",
        "created_at": created_at,
    }


def make_history(claims=None):

    claims = claims or []

    return ClaimHistoryResult(
        policy_id="POL001",
        claims=claims,
        count_last_6_months=len(claims),
        count_last_12_months=len(claims),
    )


def make_state(
    claims=None,
    duplicate=False,
    risk_level="LOW",
    flags=None,
    error=None,
    tool_calls=2,
):

    return {
        "claim_id": "C999",
        "policy_id": "POL001",
        "estimate_hash": "9" * 64,
        "history": make_history(claims),
        "duplicate": DuplicateCheckResult(
            is_duplicate=duplicate,
            matching_claim_ids=(
                ["H005"] if duplicate else []
            ),
        ),
        "decision": RiskDecision(
            risk_level=risk_level,
            flags=flags or [],
            rationale="Test risk assessment.",
        ),
        "tool_calls": tool_calls,
        "error": error,
    }


def finalize(state):

    return agent.finalize_result(state)["result"]


# --------------------------------------------------
# Normal risk assessment
# --------------------------------------------------

def test_clean_history_returns_low_risk():

    state = make_state(
        claims=[make_claim()],
    )

    result = finalize(state)

    assert result.risk_level == "LOW"
    assert result.flags == []
    assert result.needs_human_review is False
    assert result.error is None


def test_empty_history_returns_low_risk():

    result = finalize(make_state())

    assert result.risk_level == "LOW"
    assert result.needs_human_review is False


# --------------------------------------------------
# Duplicate estimate guardrail
# --------------------------------------------------

def test_duplicate_estimate_forces_high_risk():

    state = make_state(
        duplicate=True,
        risk_level="LOW",
    )

    result = finalize(state)

    assert result.risk_level == "HIGH"
    assert "DUPLICATE_ESTIMATE" in result.flags
    assert result.needs_human_review is True
    assert result.error is None


def test_model_cannot_invent_duplicate():

    state = make_state(
        duplicate=False,
        flags=["DUPLICATE_ESTIMATE"],
    )

    result = finalize(state)

    assert "DUPLICATE_ESTIMATE" not in result.flags


# --------------------------------------------------
# Frequent claims guardrail
# --------------------------------------------------

def test_frequent_claims_force_medium_risk():

    claims = [
        make_claim("H001", 30),
        make_claim("H002", 60),
        make_claim("H003", 90),
    ]

    state = make_state(
        claims=claims,
        risk_level="LOW",
    )

    result = finalize(state)

    assert result.risk_level == "MED"
    assert "FREQUENT_CLAIMS" in result.flags
    assert result.needs_human_review is True


def test_two_previous_claims_do_not_force_review():

    claims = [
        make_claim("H001", 30),
        make_claim("H002", 60),
    ]

    result = finalize(
        make_state(claims=claims)
    )

    assert result.risk_level == "LOW"
    assert "FREQUENT_CLAIMS" not in result.flags


@pytest.mark.parametrize("first_day, count, level", [(29, 3, "MED"), (28, 2, "LOW")])
def test_frequency_uses_incident_date_and_excludes_same_day_and_future_claims(first_day, count, level):
    dates = {
        "H001": date(2024, 2, first_day),
        "H002": date(2024, 3, 10),
        "H003": date(2024, 8, 30),
        "H004": date(2024, 8, 31),
        "H005": date(2024, 9, 1),
        "C999": date(2024, 8, 30),
    }
    claims = [dict(make_claim(claim_id), incident_date=incident_date,
                   created_at=datetime(2026, 1, 1, tzinfo=timezone.utc))
              for claim_id, incident_date in dates.items()]
    state = make_state(claims=claims)
    state["incident_date"] = date(2024, 8, 31)

    history = agent.get_previous_history(state)
    assert history["count_last_6_months"] == count
    assert history["count_last_12_months"] == 3
    assert {claim["claim_id"] for claim in history["claims"]} == {"H001", "H002", "H003"}
    result = finalize(state)
    assert result.risk_level == level
    assert ("FREQUENT_CLAIMS" in result.flags) == (count == 3)


def test_old_claims_do_not_trigger_frequent_claims():

    claims = [
        make_claim("H001", 250),
        make_claim("H002", 280),
        make_claim("H003", 300),
    ]

    result = finalize(
        make_state(claims=claims)
    )

    assert result.risk_level == "LOW"
    assert "FREQUENT_CLAIMS" not in result.flags


def test_current_claim_is_excluded_from_history():

    claims = [
        make_claim("H001", 30),
        make_claim("H002", 60),
        make_claim("C999", 0),
    ]

    state = make_state(claims=claims)

    history = agent.get_previous_history(state)
    result = finalize(state)

    assert history["count_last_6_months"] == 2
    assert len(history["claims"]) == 2
    assert result.risk_level == "LOW"


def test_duplicate_and_frequent_claims():

    claims = [
        make_claim("H001", 30),
        make_claim("H002", 60),
        make_claim("H003", 90),
    ]

    state = make_state(
        claims=claims,
        duplicate=True,
    )

    result = finalize(state)

    assert result.risk_level == "HIGH"
    assert "DUPLICATE_ESTIMATE" in result.flags
    assert "FREQUENT_CLAIMS" in result.flags
    assert result.needs_human_review is True


# --------------------------------------------------
# Human review rules
# --------------------------------------------------

@pytest.mark.parametrize(
    "risk_level",
    ["MED", "HIGH"],
)
def test_medium_and_high_require_review(risk_level):

    result = finalize(
        make_state(risk_level=risk_level)
    )

    assert result.needs_human_review is True


def test_suspicious_timing_requires_review():

    state = make_state(
        risk_level="LOW",
        flags=["SUSPICIOUS_TIMING"],
    )

    result = finalize(state)

    assert result.risk_level == "MED"
    assert result.needs_human_review is True


# --------------------------------------------------
# Fail-closed behaviour
# --------------------------------------------------

@pytest.mark.parametrize(
    "error",
    [
        "mcp_timeout",
        "llm_timeout",
        "mcp_context_failed",
        "risk_evaluation_failed",
        "structured_output_failed",
        "duplicate_check_failed",
        "claim_history_lookup_failed",
    ],
)
def test_errors_fail_closed(error):

    result = finalize(
        make_state(error=error)
    )

    assert result.risk_level == "HIGH"
    assert result.needs_human_review is True
    assert "ASSESSMENT_ERROR" in result.flags
    assert result.error == error


def test_missing_context_fails_closed():

    result = finalize({})

    assert result.risk_level == "HIGH"
    assert result.needs_human_review is True
    assert result.error == "incomplete_risk_context"


def test_error_preserves_duplicate_indicator():

    state = make_state(
        duplicate=True,
        error="llm_timeout",
    )

    result = finalize(state)

    assert result.risk_level == "HIGH"
    assert "DUPLICATE_ESTIMATE" in result.flags
    assert "ASSESSMENT_ERROR" in result.flags
    assert result.needs_human_review is True


# --------------------------------------------------
# Tool-call limit
# --------------------------------------------------

def test_tool_call_limit_exceeded():

    state = make_state(
        tool_calls=5,
    )

    result = finalize(state)

    assert result.risk_level == "HIGH"
    assert result.needs_human_review is True
    assert result.error == "tool_call_limit_exceeded"


def test_four_tool_calls_are_allowed():

    result = finalize(
        make_state(tool_calls=4)
    )

    assert result.error is None
    assert result.risk_level == "LOW"


# --------------------------------------------------
# Input validation
# --------------------------------------------------

@pytest.mark.parametrize(
    "field,value",
    [
        ("claim_id", ""),
        ("policy_id", ""),
        ("estimate_hash", ""),
        ("estimate_hash", "invalid-hash"),
        ("policy_id", "../invalid"),
    ],
)
def test_invalid_input_fails_closed(field, value):

    state = {
        "claim_id": "C999",
        "policy_id": "POL001",
        "estimate_hash": "9" * 64,
        "tool_calls": 0,
    }

    state[field] = value

    context = asyncio.run(
        agent.fetch_context(state)
    )

    result = finalize({
        **state,
        **context,
    })

    assert result.risk_level == "HIGH"
    assert result.needs_human_review is True
    assert result.error is not None
    assert context["tool_calls"] == 0


# --------------------------------------------------
# Mocked MCP communication
# --------------------------------------------------

@pytest.fixture
def mock_mcp(monkeypatch):

    session = AsyncMock()

    history_response = SimpleNamespace(
        isError=False,
        structuredContent=make_history(
            [make_claim()]
        ).model_dump(mode="json"),
    )

    duplicate_response = SimpleNamespace(
        isError=False,
        structuredContent={
            "is_duplicate": False,
            "matching_claim_ids": [],
        },
    )

    session.call_tool.side_effect = [
        history_response,
        duplicate_response,
    ]

    session_context = AsyncMock()
    session_context.__aenter__.return_value = session

    transport_context = AsyncMock()
    transport_context.__aenter__.return_value = (
        None,
        None,
        None,
    )

    monkeypatch.setattr(
        agent,
        "ClientSession",
        Mock(return_value=session_context),
    )

    monkeypatch.setattr(
        agent,
        "streamable_http_client",
        Mock(return_value=transport_context),
    )

    return session


def test_fetch_context_uses_two_read_only_tools(mock_mcp):

    state = make_state(tool_calls=0)

    result = asyncio.run(
        agent.fetch_context(state)
    )

    assert result["tool_calls"] == 2
    assert result.get("error") is None
    assert mock_mcp.call_tool.await_count == 2

    calls = mock_mcp.call_tool.await_args_list

    assert calls[0].args[0] == "get_claim_history"
    assert calls[1].args[0] == "check_duplicate_estimate"


def test_hard_tool_limit_prevents_extra_call(mock_mcp):

    state = make_state(tool_calls=3)

    result = asyncio.run(
        agent.fetch_context(state)
    )

    assert result["tool_calls"] == 4
    assert result["error"] == "tool_call_limit_exceeded"
    assert mock_mcp.call_tool.await_count == 1

    final = finalize({
        **state,
        **result,
    })

    assert final.risk_level == "HIGH"
    assert final.needs_human_review is True


def test_mcp_timeout_fails_closed(mock_mcp):

    mock_mcp.call_tool.side_effect = TimeoutError()

    state = make_state(tool_calls=0)

    context = asyncio.run(
        agent.fetch_context(state)
    )

    result = finalize({
        **state,
        **context,
    })

    assert context["error"] == "mcp_timeout"
    assert result.risk_level == "HIGH"
    assert result.needs_human_review is True


# --------------------------------------------------
# Mocked LLM communication
# --------------------------------------------------

@pytest.fixture
def mock_llm(monkeypatch):

    llm = Mock()
    structured_llm = AsyncMock()

    llm.with_structured_output.return_value = (
        structured_llm
    )

    monkeypatch.setattr(
        agent,
        "get_llm",
        Mock(return_value=llm),
    )

    return structured_llm


def test_llm_structured_output(mock_llm):

    mock_llm.ainvoke.return_value = {
        "parsed": RiskDecision(
            risk_level="LOW",
            flags=[],
            rationale="No significant risk indicators.",
        ),
        "parsing_error": None,
        "raw": SimpleNamespace(
            usage_metadata={
                "input_tokens": 100,
                "output_tokens": 20,
            }
        ),
    }

    state = make_state()

    result = asyncio.run(
        agent.evaluate_risk(state)
    )

    assert result["decision"].risk_level == "LOW"
    assert result["input_tokens"] == 100
    assert result["output_tokens"] == 20
    assert result.get("error") is None


def test_llm_timeout_fails_closed(mock_llm):

    mock_llm.ainvoke.side_effect = TimeoutError()

    state = make_state()

    evaluation = asyncio.run(
        agent.evaluate_risk(state)
    )

    result = finalize({
        **state,
        **evaluation,
    })

    assert evaluation["error"] == "llm_timeout"
    assert result.risk_level == "HIGH"
    assert result.needs_human_review is True


def test_llm_failure_fails_closed(mock_llm):

    mock_llm.ainvoke.side_effect = RuntimeError(
        "Simulated model failure"
    )

    state = make_state()

    evaluation = asyncio.run(
        agent.evaluate_risk(state)
    )

    result = finalize({
        **state,
        **evaluation,
    })

    assert result.risk_level == "HIGH"
    assert result.needs_human_review is True
    assert result.error == "risk_evaluation_failed"


def test_invalid_llm_output_fails_closed(mock_llm):

    mock_llm.ainvoke.return_value = {
        "parsed": None,
        "parsing_error": ValueError(
            "Invalid structured output"
        ),
        "raw": None,
    }

    state = make_state()

    evaluation = asyncio.run(
        agent.evaluate_risk(state)
    )

    result = finalize({
        **state,
        **evaluation,
    })

    assert result.risk_level == "HIGH"
    assert result.needs_human_review is True
    assert result.error == "structured_output_failed"


# --------------------------------------------------
# Complete LangGraph execution
# --------------------------------------------------

def test_complete_risk_agent_graph(mock_mcp, mock_llm):

    mock_llm.ainvoke.return_value = {
        "parsed": RiskDecision(
            risk_level="LOW",
            flags=[],
            rationale="No significant risk indicators.",
        ),
        "parsing_error": None,
        "raw": None,
    }

    result = agent.run_risk_agent(
        "C999",
        "POL001",
        "9" * 64,
        incident_date="2026-12-10",
    )

    assert result["risk_level"] == "LOW"
    assert result["needs_human_review"] is False
    assert result["error"] is None
    assert mock_mcp.call_tool.await_count == 2
    assert mock_mcp.call_tool.await_args_list[0].args == (
        "get_claim_history", {"policy_id": "POL001", "incident_date": "2026-12-10"},
    )
    assert mock_llm.ainvoke.await_count == 1


@pytest.mark.parametrize("job_variables, error", [
    ({}, None),
    ({"estimate_hash": "9" * 64, "incident_date": "2026-12-10"}, "mcp_timeout"),
])
def test_risk_worker_contract(monkeypatch, job_variables, error):
    tasks = []
    worker = Mock(work=AsyncMock())
    worker.task.return_value = tasks.append
    channel = Mock()
    monkeypatch.setenv("ZEEBE_ADDRESS", "zeebe:26500")
    monkeypatch.setattr(risk_worker, "ZeebeWorker", Mock(return_value=worker))
    monkeypatch.setattr(risk_worker, "create_insecure_channel", channel)
    run_agent = Mock(return_value={
        "risk_level": "HIGH" if error else "MED", "flags": [], "rationale": "Review required",
        "needs_human_review": True, "error": error,
    })
    monkeypatch.setattr(risk_worker, "run_risk_agent", run_agent)

    asyncio.run(risk_worker.main())
    result = asyncio.run(tasks[0]("C999", "POL001", **job_variables))

    channel.assert_called_once_with(grpc_address="zeebe:26500")
    worker.task.assert_called_once_with(task_type="risk-agent", timeout_ms=120_000)
    run_agent.assert_called_once_with(
        "C999", "POL001", job_variables.get("estimate_hash", ""),
        incident_date=job_variables.get("incident_date"),
    )
    assert result["risk_needs_review"] is True
    assert "needs_human_review" not in result
    assert result["risk_error"] == error
