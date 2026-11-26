import json
import pytest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

with open(ROOT / "data/sample_claims.json", encoding="utf-8") as f:
    CLAIMS = json.load(f)

@pytest.mark.skip(reason="Awaiting Member 3 RAG implementation")
@pytest.mark.parametrize(
    "claim",
    [c for c in CLAIMS if c["expected"]["policy_active"]],
    ids=lambda c: c["claim_id"]
)
def test_intake_coverage_and_citations(claim):
    pass
