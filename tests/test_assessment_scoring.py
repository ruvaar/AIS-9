"""Optional evaluation must fail before Docker or a model can be contacted."""
from pathlib import Path
import subprocess
import sys

import pytest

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
