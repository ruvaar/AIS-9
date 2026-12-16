"""Append small, caller-selected execution metrics to the shared JSONL log."""

from datetime import datetime, timezone
import json
import logging
from pathlib import Path


AGENT_RUNS_PATH = Path(__file__).resolve().parents[1] / "logs" / "agent_runs.jsonl"
logger = logging.getLogger(__name__)


def log_agent_run(**metrics) -> None:
    entry = {"timestamp": datetime.now(timezone.utc).isoformat(), **metrics}
    try:
        AGENT_RUNS_PATH.parent.mkdir(parents=True, exist_ok=True)
        with AGENT_RUNS_PATH.open("ab", buffering=0) as log:
            log.write((json.dumps(entry, allow_nan=False) + "\n").encode("utf-8"))
    except OSError:
        # An unavailable log directory must not change the agent's outcome.
        logger.warning("Could not append agent execution metrics")
