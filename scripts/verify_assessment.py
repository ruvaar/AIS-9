"""Live assessment checks: seeded backend, MCP and configured Gemini required.

Run all seven fixtures: python scripts/verify_assessment.py
Or select one: python scripts/verify_assessment.py RE-C003-VALID
Makes real model calls; does not run Camunda or write database records.
"""

import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from agents.assessment_agent.agent import run_assessment_agent
from agents.assessment_agent.schemas import AssessmentResult


def main():
    expected = json.loads((ROOT / "tests/fixtures/repair_estimate_expected.json").read_text(encoding="utf-8"))
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("document_ids", nargs="*")
    args = parser.parse_args()
    for document_id in args.document_ids or expected:
        if document_id not in expected:
            parser.error(f"Unknown fixture: {document_id}")
        oracle = expected[document_id]
        result = AssessmentResult.model_validate(run_assessment_agent(oracle["claim_id"], document_id))
        print(result.model_dump_json(indent=2), flush=True)
        assert result.assessment_error is None, f"Technical/document retrieval failure: {result.assessment_error}"
        assert result.declared_total_eur == oracle["declared_total_eur"]
        assert result.calculated_total_eur == oracle["calculated_total_eur"]
        assert [float(item.amount) for item in result.line_items] == oracle["line_amounts_eur"]
        assert result.estimate_number == document_id and result.currency == "EUR"
        assert oracle["workshop"].removesuffix(" (fictional)") in (result.workshop_name or "")
        assert result.validation_passed == oracle["document_valid"], result.validation_errors
        assert result.assessment_needs_review == oracle["needs_human_review"]
        assert result.total_eur == (oracle["calculated_total_eur"] if oracle["document_valid"] else None)
        if "INCORRECT_TOTAL" in document_id:
            assert "declared_total_mismatch" in result.validation_errors
        if "MISSING_TOTAL" in document_id:
            assert "missing_declared_total" in result.validation_errors
        print(f"PASS: {document_id}", flush=True)


if __name__ == "__main__":
    main()
