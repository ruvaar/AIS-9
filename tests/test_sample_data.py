import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

with open(ROOT / "data/sample_claims.json", encoding="utf-8") as f:
    CLAIMS = json.load(f)


def test_policy_pdf_exists():
    path = ROOT / "data/insurance_terms.pdf"
    assert path.is_file()
    assert path.read_bytes().startswith(b"%PDF-")


def test_claim_count():
    assert len(CLAIMS) == 10


def test_unique_claim_ids():
    ids = [c["claim_id"] for c in CLAIMS]
    assert len(ids) == len(set(ids))


def test_required_fields():
    required = {
        "claim_id",
        "policy_id",
        "incident_date",
        "incident_description",
        "repair_estimate_eur",
        "expected"
    }
    for claim in CLAIMS:
        assert required.issubset(claim.keys())


def test_valid_repair_amounts():
    for claim in CLAIMS:
        assert claim["repair_estimate_eur"] > 0


def test_valid_article_references():
    for claim in CLAIMS:
        articles = claim["expected"]["relevant_articles"]
        assert len(articles) > 0
        assert all(1 <= article <= 12 for article in articles)


def test_all_decision_types_present():
    decisions = {c["expected"]["decision"] for c in CLAIMS}
    assert decisions == {
        "AUTO_APPROVE",
        "AUTO_REJECT",
        "ESCALATE_ADJUSTER"
    }


def test_expected_approval_boundaries():
    for claim in CLAIMS:
        expected = claim["expected"]

        if expected["decision"] == "AUTO_APPROVE":
            assert expected["policy_active"] is True
            assert expected["covered"] is True
            assert expected["risk_level"] == "LOW"
            assert claim["repair_estimate_eur"] <= 2000


def test_expired_policies_rejected():
    for claim in CLAIMS:
        if not claim["expected"]["policy_active"]:
            assert claim["expected"]["decision"] == "AUTO_REJECT"


def test_excluded_claims_not_approved():
    for claim in CLAIMS:
        if claim["expected"]["covered"] is False:
            assert claim["expected"]["decision"] != "AUTO_APPROVE"
