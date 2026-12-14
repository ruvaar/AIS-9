import json
from decimal import Decimal
from pathlib import Path
import re

import pytest
from pypdf import PdfReader

from scripts.generate_repair_estimates import generate

ROOT = Path(__file__).resolve().parents[1]
DOCUMENTS = ROOT / "data/repair_estimates"
EXPECTED = json.loads(
    (ROOT / "tests/fixtures/repair_estimate_expected.json").read_text(encoding="utf-8")
)
CLAIMS = {
    claim["claim_id"]: claim
    for claim in json.loads((ROOT / "data/sample_claims.json").read_text(encoding="utf-8"))
}


def test_fixture_inventory():
    assert len(EXPECTED) == 7
    assert {entry["storage_key"] for entry in EXPECTED.values()} == {
        path.name for path in DOCUMENTS.glob("*.pdf")
    }
    valid_claims = {
        EXPECTED[key]["claim_id"] for key, value in EXPECTED.items() if value["document_valid"]
    }
    assert valid_claims == {"C001", "C002", "C003", "C004", "C005"}
    assert len({value["workshop"] for value in EXPECTED.values()}) == 3


@pytest.mark.parametrize("document_id", list(EXPECTED))
def test_readable_pdf_content_and_financials(document_id):
    entry = EXPECTED[document_id]
    expected = EXPECTED[document_id]
    claim = CLAIMS[entry["claim_id"]]
    reader = PdfReader(DOCUMENTS / entry["storage_key"], strict=True)
    assert len(reader.pages) == 1
    assert not reader.is_encrypted
    page = reader.pages[0]
    assert len(page.images) == 0
    text = page.extract_text()
    normalized = " ".join(text.split())
    for value in (
        "SYNTHETIC DOCUMENT", "fictional", document_id, entry["claim_id"],
        "2026-11-21", claim["incident_date"], claim["incident_description"],
        expected["workshop"], expected["vehicle"], f"SYN-{entry['claim_id']}", "EUR",
    ):
        assert value in normalized

    # Independently parse each workshop's quantity, unit rate and extension.
    patterns = [
        r"(\d+) x ([\d.]+) EUR = ([\d.]+) EUR",
        r"Units (\d+) @ EUR ([\d.]+); extended EUR ([\d.]+)",
        r"(\d+) units; price ([\d.]+) EUR; charge ([\d.]+) EUR",
    ]
    rows = [match for pattern in patterns for match in re.findall(pattern, text)]
    amounts = []
    for quantity, unit_price, amount in rows:
        assert Decimal(quantity) * Decimal(unit_price) == Decimal(amount)
        amounts.append(Decimal(amount))
    assert amounts == expected["line_amounts_eur"]
    assert sum(amounts) == expected["calculated_total_eur"] == claim["repair_estimate_eur"]

    total_pattern = (
        r"(?:Declared total: ([\d.]+) EUR|Quotation grand total EUR ([\d.]+)"
        r"|Total proposed cost: EUR ([\d.]+))"
    )
    totals = [Decimal(next(value for value in row if value)) for row in re.findall(total_pattern, text)]
    declared = expected["declared_total_eur"]
    assert totals == ([] if declared is None else [Decimal(declared)])
    issues = []
    if not totals:
        issues.append("MISSING_DECLARED_TOTAL")
    elif totals[0] != sum(amounts):
        issues.append("DECLARED_TOTAL_MISMATCH")
    assert issues == expected["issues"]
    assert expected["document_valid"] == (not issues)
    assert expected["needs_human_review"] == bool(issues)


def test_generation_is_reproducible(tmp_path):
    generated = generate(tmp_path)
    assert set(generated) == {entry["storage_key"] for entry in EXPECTED.values()}
    assert {path.name for path in tmp_path.iterdir()} == set(generated)
    for filename in generated:
        assert (tmp_path / filename).read_bytes() == (DOCUMENTS / filename).read_bytes()
