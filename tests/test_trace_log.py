import json
from datetime import datetime, timedelta

from agents import trace_log


def test_agent_runs_append_as_utc_json_lines(tmp_path, monkeypatch):
    path = tmp_path / "logs" / "agent_runs.jsonl"
    monkeypatch.setattr(trace_log, "AGENT_RUNS_PATH", path)

    trace_log.log_agent_run("intake", "claim-1", 12.5, {"covered": True})
    trace_log.log_agent_run("risk", "claim-1", 23, {"risk_level": "HIGH"}, "mcp_timeout")

    first, second = map(json.loads, path.read_text(encoding="utf-8").splitlines())
    assert datetime.fromisoformat(first.pop("timestamp")).utcoffset() == timedelta(0)
    assert first == {"agent": "intake", "claim_id": "claim-1", "duration_ms": 12.5,
                     "output": {"covered": True}, "error": None}
    assert second["agent"] == "risk" and second["output"] == {"risk_level": "HIGH"}
    assert second["error"] == "mcp_timeout"


def test_unwritable_trace_does_not_raise(tmp_path, monkeypatch):
    blocked = tmp_path / "logs"
    blocked.write_text("existing file")
    monkeypatch.setattr(trace_log, "AGENT_RUNS_PATH", blocked / "agent_runs.jsonl")

    trace_log.log_agent_run("assessment", "claim-1", 10, {"validation_passed": False})

    assert blocked.read_text() == "existing file"
