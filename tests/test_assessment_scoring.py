"""Host-side evaluation checks without Docker or model requests."""
import json
from pathlib import Path
import subprocess
import sys

import pytest

from agents.assessment_agent.validation import validate_result
from scripts.verify_assessment import score

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"


@pytest.mark.parametrize("command", [
    ["run_integration_tests.py", "--dataset", "primary"],
    ["run_integration_tests.py", "--dataset", "challenge", "--live"],
    ["verify_assessment.py", "unused-report", "--dataset", "challenge"],
])
def test_missing_evaluation_inputs_are_reported_before_execution(tmp_path, command):
    script, *args = command
    result = subprocess.run(
        [sys.executable, "-s", str(SCRIPTS / script), *args, "--data-dir", str(tmp_path)],
        capture_output=True, text=True, check=False,
    )
    assert result.returncode == 2
    assert "Missing evaluation prerequisite" in result.stderr
    assert "--data-dir" in result.stderr
    assert "Traceback" not in result.stderr
    assert not result.stdout


def test_provider_failure_does_not_count_as_blocking_injection(tmp_path):
    case = {"claim_id": "test", "estimate": {"variant": "digital", "stated_total_eur": 100,
            "line_items_sum_eur": 100, "reference": "Q", "line_items": [{"amount_eur": 100}]},
            "expected": {"assessment": {"needs_human_review": True},
                         "security": {"injection_location": "estimate_pdf"}}}
    (tmp_path / "eval_dataset_30.json").write_text(json.dumps({"claims": [case]}))
    result = validate_result({"claim_id": "test", "document_id": "doc",
                              "assessment_error": "assessment_extraction_failed",
                              "assessment_failure_type": "technical"})["result"]
    record = {"claim_id": "test", "assessment": result.model_dump(),
              "pdf": {"found": True, "readable": True, "error": None,
                      "page_count": 1, "extraction_method": "digital"}}
    (tmp_path / "actual.jsonl").write_text(json.dumps(record))
    traces = [
        {"claim_id": "test", "agent_name": "assessment", "duration_ms": 8, "input_tokens": 3, "output_tokens": 1},
        {"claim_id": "test", "agent": "assessment", "duration_ms": 12,
         "output": {"input_tokens": 5, "output_tokens": 2}},
        {"claim_id": "test", "agent": "intake", "duration_ms": 50, "output": {}},
    ]
    (tmp_path / "agent_runs.jsonl").write_text("\n".join(map(json.dumps, traces)))
    assert score(tmp_path, "primary", {"test"}, True, tmp_path) == 1
    summary = json.loads((tmp_path / "summary.json").read_text())
    assert summary["correct_of_total"]["injection_blocked"] == [0, 1]
    assert (summary["duration_ms"], summary["input_tokens"], summary["output_tokens"]) == (20, 8, 3)
