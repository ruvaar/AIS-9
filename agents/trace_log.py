from datetime import datetime, timezone
import json
import logging
from pathlib import Path
from threading import Lock


AGENT_RUNS_PATH = Path(__file__).resolve().parents[1] / "logs" / "agent_runs.jsonl"
logger = logging.getLogger(__name__)
append_lock = Lock()


def log_agent_run(agent: str, claim_id: str, duration_ms: float, output: dict, error: str | None = None) -> None:
    entry = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "agent": agent,
        "claim_id": claim_id,
        "duration_ms": duration_ms,
        "output": output,
        "error": error,
    }
    try:
        line = json.dumps(entry, allow_nan=False).encode("utf-8") + b"\n"
        AGENT_RUNS_PATH.parent.mkdir(parents=True, exist_ok=True)
        with append_lock, AGENT_RUNS_PATH.open("ab", buffering=0) as log:
            log.write(line)
    except Exception:
        logger.warning("Could not append agent trace")
