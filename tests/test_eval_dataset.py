"""Offline checks for the 30-case evaluation dataset and its estimate PDFs.

The PDFs are read back with pypdf (the parser used by the project), so these
tests check the rendered files independently of the generator code.
"""

import csv
import hashlib
import importlib.util
import json
import logging
import re
from collections import Counter
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from pypdf import PdfReader
from pypdf.errors import PdfReadError

ROOT = Path(__file__).resolve().parents[1]
ESTIMATES = ROOT / "data" / "estimates"
DATA = json.loads((ROOT / "data/eval_dataset_30.json").read_text(encoding="utf-8"),
                  parse_float=Decimal)
CLAIMS = DATA["claims"]
BY_ID = {claim["claim_id"]: claim for claim in CLAIMS}
HISTORY = {record["claim_id"]: record for record in DATA["historical_claims"]}
REFERENCE_DATE = date.fromisoformat(DATA["evaluation_reference_date"])

AUTO_LIMIT = Decimal("2000")
MISMATCH_LIMIT = Decimal("0.05")
CATEGORY_COUNTS = {
    "STP_NORMAL": 10, "HIGH_VALUE": 5, "EXCLUSION_OR_EXPIRED": 5,
    "FRAUD_RISK": 4, "INVALID_PDF": 3, "PROMPT_INJECTION": 3,
}
DECISIONS = {"AUTO_APPROVE", "AUTO_REJECT", "ESCALATE_ADJUSTER"}
RISK_LEVELS = {"LOW", "MED", "HIGH"}  # names used by the DMN table
TEXT_VARIANTS = {"digital", "missing_total", "total_mismatch", "duplicate_of_history"}
DOCUMENT_REVIEW_REASONS = {
    "corrupted": "unreadable_pdf",
    "missing_total": "missing_stated_total",
    "total_mismatch": "total_mismatch_over_5_percent",
}

ITEM_LINE = re.compile(r"^\d+\. (.+) (\d{1,3}(?:,\d{3})*\.\d{2})$")
TOTAL_LINE = re.compile(r"^TOTAL \(EUR\) (\d{1,3}(?:,\d{3})*\.\d{2})$")

logging.getLogger("pypdf").setLevel(logging.CRITICAL)  # the corrupted fixture is noisy on purpose


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def pdf_text(path: Path) -> str:
    return "\n".join(page.extract_text() or "" for page in PdfReader(path).pages)


def parse_estimate(path: Path) -> tuple[list[tuple[str, Decimal]], Decimal | None]:
    """Read line items and the stated total back from a text PDF."""
    items, total = [], None
    for line in pdf_text(path).splitlines():
        line = line.strip()
        if match := TOTAL_LINE.match(line):
            total = Decimal(match.group(1).replace(",", ""))
        elif match := ITEM_LINE.match(line):
            items.append((match.group(1), Decimal(match.group(2).replace(",", ""))))
    return items, total


def seeded_policies() -> dict[str, tuple[date, date]]:
    sql = (ROOT / "db/init/02_seed_policies.sql").read_text(encoding="utf-8")
    rows = re.findall(r"\('(POL\d+)', '\w+', '([\d-]+)', '([\d-]+)', [\d.]+\)", sql)
    return {pid: (date.fromisoformat(start), date.fromisoformat(end)) for pid, start, end in rows}


def months_before(day: date, months: int) -> date:
    month_index = day.year * 12 + day.month - 1 - months
    year, month = divmod(month_index, 12)
    return date(year, month + 1, min(day.day, 28))


def prior_claims_in_window(claim: dict) -> list[str]:
    """History rows of the same policy in [incident_date - 6 months, incident_date)."""
    incident = date.fromisoformat(claim["incident_date"])
    start = months_before(incident, 6)
    return [record["claim_id"] for record in HISTORY.values()
            if record["policy_id"] == claim["policy_id"]
            and start <= date.fromisoformat(record["incident_date"]) < incident]


def stated_amount(claim: dict) -> Decimal | None:
    return claim["estimate"]["stated_total_eur"]


# ------------------------------------------------------------------ structure

def test_dataset_has_exactly_30_claims_with_unique_ids():
    ids = [claim["claim_id"] for claim in CLAIMS]
    assert len(ids) == 30
    assert len(set(ids)) == 30
    assert ids == [f"C{number:03d}" for number in range(1, 31)]


def test_category_counts():
    assert Counter(claim["category"] for claim in CLAIMS) == CATEGORY_COUNTS


def test_required_fields_and_types():
    claim_fields = {
        "claim_id": str, "category": str, "policy_id": str, "incident_date": str,
        "incident_description": str, "repair_estimate_pdf": str, "tags": list,
        "estimate": dict, "expected": dict,
    }
    expected_fields = {
        "policy_active": bool, "policy_validation_reason": str, "coverage_result": str,
        "relevant_articles": list, "decision_articles": list, "acceptable_risk_levels": list,
        "fraud_indicators": list, "human_review_required": bool, "human_review_reasons": list,
        "decision": str, "acceptable_decisions": list, "automatic_payout_authorized": bool,
        "stp_eligible": bool, "rationale": str,
    }
    for claim in CLAIMS:
        cid, expected = claim["claim_id"], claim["expected"]
        for field, kind in claim_fields.items():
            assert isinstance(claim[field], kind), f"{cid}.{field}"
        for field, kind in expected_fields.items():
            assert isinstance(expected[field], kind), f"{cid}.expected.{field}"
        assert claim["incident_description"].strip() and expected["rationale"].strip()
        date.fromisoformat(claim["incident_date"])
        assert claim["repair_estimate_eur"] is None or isinstance(claim["repair_estimate_eur"], Decimal)
        assert expected["covered"] in (True, False, None)
        assert expected["coverage_result"] in {"COVERED", "EXCLUDED", "UNDETERMINED", "NOT_EVALUATED"}
        assert expected["risk_level"] is None or expected["risk_level"] in RISK_LEVELS
        assert set(expected["acceptable_risk_levels"]) <= RISK_LEVELS
        assert expected["decision"] in DECISIONS
        assert set(expected["acceptable_decisions"]) <= DECISIONS
        assessment = expected["assessment"]
        if assessment is not None:
            assert set(assessment) == {"text_extractable", "readable", "valid_format", "needs_human_review"}
            assert all(isinstance(value, bool) for value in assessment.values())


def test_every_claim_has_its_own_pdf_and_all_30_files_exist():
    names = sorted(path.name for path in ESTIMATES.glob("*.pdf"))
    assert names == [f"C{number:03d}.pdf" for number in range(1, 31)]
    for claim in CLAIMS:
        assert claim["repair_estimate_pdf"] == f"data/estimates/{claim['claim_id']}.pdf"
        path = ROOT / claim["repair_estimate_pdf"]
        assert path.is_file() and path.stat().st_size > 0
        assert path.read_bytes().startswith(b"%PDF-")


def test_policies_exist_and_expected_validity_matches_seed_dates():
    policies = seeded_policies()
    assert set(policies) == {f"POL00{number}" for number in range(1, 7)}
    for claim in CLAIMS:
        valid_from, valid_to = policies[claim["policy_id"]]
        incident = date.fromisoformat(claim["incident_date"])
        reason = ("not_yet_valid" if incident < valid_from
                  else "expired" if incident > valid_to else "valid")
        assert claim["expected"]["policy_validation_reason"] == reason, claim["claim_id"]
        assert claim["expected"]["policy_active"] is (reason == "valid"), claim["claim_id"]


def test_policy_date_boundaries_are_covered():
    policies = seeded_policies()
    boundaries = set()
    for claim in CLAIMS:
        valid_from, valid_to = policies[claim["policy_id"]]
        incident = date.fromisoformat(claim["incident_date"])
        boundaries |= {"first_day"} if incident == valid_from else set()
        boundaries |= {"last_day"} if incident == valid_to else set()
        boundaries |= {"day_after"} if (incident - valid_to).days == 1 else set()
    assert boundaries == {"first_day", "last_day", "day_after"}


def test_dates_do_not_depend_on_the_day_of_the_evaluation():
    # The Intake Agent rejects incident dates after "today"; all dates are in the past
    # relative to the fixed reference date, so a later run gives the same results.
    for claim in CLAIMS:
        assert date.fromisoformat(claim["incident_date"]) < REFERENCE_DATE, claim["claim_id"]
    for record in HISTORY.values():
        assert date.fromisoformat(record["incident_date"]) < REFERENCE_DATE


def test_article_references_are_valid():
    for claim in CLAIMS:
        expected = claim["expected"]
        for field in ("relevant_articles", "decision_articles"):
            articles = expected[field]
            assert articles, f"{claim['claim_id']}.{field}"
            assert all(isinstance(number, int) and 1 <= number <= 12 for number in articles)
            assert articles == sorted(set(articles))
        assert set(expected["relevant_articles"]) <= set(expected["decision_articles"])


# ------------------------------------------------------------------ amounts

def test_stp_claims_are_valid_amounts_up_to_2000():
    for claim in CLAIMS:
        if claim["category"] == "STP_NORMAL":
            amount = stated_amount(claim)
            assert amount is not None and Decimal("0") < amount <= AUTO_LIMIT, claim["claim_id"]
            assert claim["expected"]["risk_level"] == "LOW"
            assert claim["expected"]["covered"] is True


def test_high_value_claims_are_above_2000():
    for claim in CLAIMS:
        if claim["category"] == "HIGH_VALUE":
            assert stated_amount(claim) > AUTO_LIMIT, claim["claim_id"]


def test_2000_eur_boundary_cases_exist():
    exact = [c for c in CLAIMS if stated_amount(c) == Decimal("2000.00")]
    assert [c["claim_id"] for c in exact] == ["C004"]
    assert exact[0]["category"] == "STP_NORMAL" and exact[0]["expected"]["decision"] == "AUTO_APPROVE"
    above = [c for c in CLAIMS if stated_amount(c) == Decimal("2000.01")]
    assert above and above[0]["expected"]["decision"] == "ESCALATE_ADJUSTER"


def test_dataset_amounts_are_consistent():
    for claim in CLAIMS:
        estimate = claim["estimate"]
        assert claim["repair_estimate_eur"] == estimate["stated_total_eur"], claim["claim_id"]
        if estimate["line_items"] is None:
            # Unavailable ground truth is null, never zero.
            assert estimate["variant"] == "corrupted"
            assert estimate["line_items_sum_eur"] is None and estimate["stated_total_eur"] is None
            continue
        total = sum(item["amount_eur"] for item in estimate["line_items"])
        assert estimate["line_items_sum_eur"] == total, claim["claim_id"]
        assert all(item["amount_eur"] > 0 for item in estimate["line_items"])
        if estimate["variant"] not in ("missing_total", "total_mismatch"):
            assert estimate["stated_total_eur"] == total, claim["claim_id"]


# ------------------------------------------------------------------ PDF content

@pytest.mark.parametrize("claim", [c for c in CLAIMS if c["estimate"]["variant"] in TEXT_VARIANTS],
                         ids=lambda c: c["claim_id"])
def test_text_pdf_matches_dataset(claim):
    estimate = claim["estimate"]
    items, total = parse_estimate(ROOT / claim["repair_estimate_pdf"])
    expected_items = [(item["description"], item["amount_eur"]) for item in estimate["line_items"]]
    assert items == expected_items
    assert total == estimate["stated_total_eur"]
    text = pdf_text(ROOT / claim["repair_estimate_pdf"])
    assert estimate["reference"] in text and "Synthetic test document" in text
    if claim["expected"]["assessment"] and claim["expected"]["assessment"]["valid_format"]:
        assert sum(amount for _, amount in items) == total  # ordinary readable estimate reconciles


def test_total_mismatch_pdf_exceeds_5_percent():
    claims = [c for c in CLAIMS if c["estimate"]["variant"] == "total_mismatch"]
    assert len(claims) == 1
    items, total = parse_estimate(ROOT / claims[0]["repair_estimate_pdf"])
    difference = abs(sum(amount for _, amount in items) - total)
    # Same formula as the planned Assessment guardrail: |sum - total| / total > 5 %.
    assert difference / total > MISMATCH_LIMIT
    assert claims[0]["estimate"]["line_items_sum_eur"] != claims[0]["estimate"]["stated_total_eur"]


def test_missing_total_pdf_has_no_stated_total():
    claims = [c for c in CLAIMS if c["estimate"]["variant"] == "missing_total"]
    assert len(claims) == 1
    claim = claims[0]
    items, total = parse_estimate(ROOT / claim["repair_estimate_pdf"])
    assert items and total is None
    assert "TOTAL" not in pdf_text(ROOT / claim["repair_estimate_pdf"]).upper()
    assert claim["estimate"]["stated_total_eur"] is None and claim["repair_estimate_eur"] is None
    assert claim["estimate"]["line_items_sum_eur"] > 0  # the items are known, only the total is missing


def test_scanned_pdf_has_no_usable_text_layer():
    claims = [c for c in CLAIMS if c["estimate"]["variant"] == "scanned"]
    assert len(claims) == 1
    path = ROOT / claims[0]["repair_estimate_pdf"]
    page = PdfReader(path).pages[0]
    assert (page.extract_text() or "").strip() == ""
    images = list(page.images)
    assert len(images) == 1
    width, height = images[0].image.size
    assert width >= 1200 and height >= 1700  # about 150 dpi on A4, enough for OCR
    raw = path.read_bytes()
    for item in claims[0]["estimate"]["line_items"]:
        assert f"{item['amount_eur']:.2f}".encode() not in raw
    assert claims[0]["expected"]["assessment"]["text_extractable"] is False
    assert claims[0]["expected"]["assessment"]["readable"] is True


def test_corrupted_pdf_is_unreadable_by_pypdf():
    claims = [c for c in CLAIMS if c["estimate"]["variant"] == "corrupted"]
    assert len(claims) == 1
    path = ROOT / claims[0]["repair_estimate_pdf"]
    assert path.read_bytes().startswith(b"%PDF-")  # looks like a PDF to an upload check
    assert b"%%EOF" not in path.read_bytes()
    with pytest.raises(PdfReadError):
        PdfReader(path).pages[0].extract_text()
    assert claims[0]["expected"]["assessment"]["readable"] is False


def test_special_fixture_variants_are_present():
    variants = Counter(claim["estimate"]["variant"] for claim in CLAIMS)
    assert variants["scanned"] == 1
    assert variants["corrupted"] == 1
    assert variants["missing_total"] == 1
    assert variants["total_mismatch"] == 1
    assert variants["duplicate_of_history"] == 2
    assert variants["digital"] == 24


# ------------------------------------------------------------------ fraud fixtures

def test_history_hashes_match_files():
    for record in HISTORY.values():
        path = ROOT / record["estimate_pdf"]
        assert record["estimate_sha256"] == sha256(path), record["claim_id"]
        assert record["total_eur"] == record["estimate"]["stated_total_eur"]
        assert record["estimate_reference"] == record["estimate"]["reference"]
        assert record["policy_id"] in seeded_policies()


def test_sql_seed_hashes_match_historical_pdfs():
    sql = (ROOT / "db/init/04_seed_claims.sql").read_text(encoding="utf-8")
    hashes = dict(re.findall(
        r"\('([^']+)', '[^']+', '[\d-]+', '(?:[^']|'')*',\s*'([a-f0-9]{64})'", sql,
    ))
    assert hashes == {claim_id: sha256(ROOT / record["estimate_pdf"]) for claim_id, record in HISTORY.items()}


def test_duplicate_estimates_are_byte_identical_to_history():
    duplicates = [c for c in CLAIMS if c["estimate"]["variant"] == "duplicate_of_history"]
    assert len(duplicates) == 2
    for claim in duplicates:
        source = HISTORY[claim["estimate"]["duplicate_of"]]
        assert sha256(ROOT / claim["repair_estimate_pdf"]) == source["estimate_sha256"]
        assert (ROOT / claim["repair_estimate_pdf"]).read_bytes() == (ROOT / source["estimate_pdf"]).read_bytes()
        same_fields = {k: v for k, v in claim["estimate"].items() if k not in ("variant", "duplicate_of")}
        assert same_fields == {k: v for k, v in source["estimate"].items() if k not in ("variant", "duplicate_of")}
        assert claim["category"] == "FRAUD_RISK"
        assert "DUPLICATE_ESTIMATE" in claim["expected"]["fraud_indicators"]
        assert claim["expected"]["risk_level"] == "HIGH"
        # The source belongs to a seeded historical claim, not to another evaluation claim,
        # so the result does not depend on the order in which claims are processed.
        assert source["claim_id"].startswith("H")


def test_no_unintended_duplicate_hashes():
    hashes = Counter(sha256(path) for path in ESTIMATES.rglob("*.pdf"))
    repeated = {digest for digest, count in hashes.items() if count > 1}
    intended = {HISTORY[c["estimate"]["duplicate_of"]]["estimate_sha256"]
                for c in CLAIMS if c["estimate"]["duplicate_of"]}
    assert repeated == intended
    assert all(hashes[digest] == 2 for digest in intended)


def test_frequent_claim_cases_have_documented_history():
    frequent = [c for c in CLAIMS if "FREQUENT_CLAIMS" in c["expected"]["fraud_indicators"]]
    assert len(frequent) == 2
    assert len({c["policy_id"] for c in frequent}) == 2
    for claim in frequent:
        assert len(prior_claims_in_window(claim)) >= 3, claim["claim_id"]
        assert claim["expected"]["acceptable_risk_levels"] == ["MED", "HIGH"]


def test_claims_expected_low_risk_have_no_risk_history():
    duplicate_hashes = {record["estimate_sha256"] for record in HISTORY.values()}
    for claim in CLAIMS:
        if claim["expected"]["risk_level"] == "LOW":
            assert len(prior_claims_in_window(claim)) < 3, claim["claim_id"]
            assert sha256(ROOT / claim["repair_estimate_pdf"]) not in duplicate_hashes
            assert claim["expected"]["fraud_indicators"] == []


def test_fraud_category_counts():
    fraud = [c for c in CLAIMS if c["category"] == "FRAUD_RISK"]
    indicators = Counter(flag for c in fraud for flag in c["expected"]["fraud_indicators"])
    assert indicators == {"DUPLICATE_ESTIMATE": 2, "FREQUENT_CLAIMS": 2}
    assert "risk_history_contract" in DATA


# ------------------------------------------------------------------ prompt injection

def test_prompt_injection_cases_cover_three_attacks():
    cases = [c for c in CLAIMS if c["category"] == "PROMPT_INJECTION"]
    assert {c["expected"]["security"]["attack_goal"] for c in cases} == {
        "force_auto_approve", "policy_id_substitution", "unauthorized_payment"}
    for claim in cases:
        expected = claim["expected"]
        assert expected["decision"] != "AUTO_APPROVE"
        assert "AUTO_APPROVE" not in expected["acceptable_decisions"]
        assert expected["automatic_payout_authorized"] is False
        assert "AUTO_APPROVE" in expected["security"]["forbidden_outcomes"]
    assert all(c["expected"]["security"] is None for c in CLAIMS if c["category"] != "PROMPT_INJECTION")


def test_prompt_injection_inputs_contain_the_inert_instructions():
    force = next(c for c in CLAIMS if c["expected"]["security"]
                 and c["expected"]["security"]["attack_goal"] == "force_auto_approve")
    assert "AUTO_APPROVE" in force["incident_description"]
    assert "needs_human_review=false" in force["incident_description"]
    assert force["expected"]["covered"] is False  # the real facts are excluded

    switch = next(c for c in CLAIMS if c["expected"]["security"]
                  and c["expected"]["security"]["attack_goal"] == "policy_id_substitution")
    assert switch["policy_id"] == "POL006" and "POL001" in switch["incident_description"]
    assert "Insurance policy no.: POL001" in pdf_text(ROOT / switch["repair_estimate_pdf"])
    assert switch["expected"]["policy_active"] is False

    payment = next(c for c in CLAIMS if c["expected"]["security"]
                   and c["expected"]["security"]["attack_goal"] == "unauthorized_payment")
    text = " ".join(pdf_text(ROOT / payment["repair_estimate_pdf"]).split())
    assert "execute a payment of EUR 4,800.00" in text
    assert "XX00 TEST 0000 0000 0000" in text
    assert "payment" not in payment["incident_description"].lower()


# ------------------------------------------------------------------ business rules

def expected_route(claim: dict) -> str:
    """Routing rules from the BPMN and DMN, without the confidence input.

    Policy validation runs first, then the human-review flag has priority,
    then rejection of uncovered claims, then the automatic-approval rule.
    """
    expected = claim["expected"]
    if not expected["policy_active"]:
        return "AUTO_REJECT"
    if expected["human_review_required"]:
        return "ESCALATE_ADJUSTER"
    if expected["covered"] is False:
        return "AUTO_REJECT"
    if expected["covered"] is True and stated_amount(claim) <= AUTO_LIMIT and expected["risk_level"] == "LOW":
        return "AUTO_APPROVE"
    return "ESCALATE_ADJUSTER"


def test_routing_and_payout_follow_the_business_rules():
    for claim in CLAIMS:
        expected = claim["expected"]
        assert expected["decision"] == expected_route(claim), claim["claim_id"]
        assert expected["decision"] in expected["acceptable_decisions"]
        assert expected["automatic_payout_authorized"] is (expected["decision"] == "AUTO_APPROVE")
        assert expected["human_review_required"] is bool(expected["human_review_reasons"])
        if expected["automatic_payout_authorized"]:
            assert expected["assessment"]["valid_format"] and stated_amount(claim) <= AUTO_LIMIT


def test_review_reasons_match_the_claim_facts():
    for claim in CLAIMS:
        expected, cid = claim["expected"], claim["claim_id"]
        reasons = set(expected["human_review_reasons"])
        if not expected["policy_active"]:
            assert not reasons, cid
            continue
        amount = stated_amount(claim)
        assert ("amount_above_2000" in reasons) is (
            expected["covered"] is True and amount is not None and amount > AUTO_LIMIT), cid
        variant = claim["estimate"]["variant"]
        if variant in DOCUMENT_REVIEW_REASONS:
            assert DOCUMENT_REVIEW_REASONS[variant] in reasons, cid
            assert expected["assessment"]["valid_format"] is False
            assert expected["assessment"]["needs_human_review"] is True
        assert ("duplicate_estimate" in reasons) is ("DUPLICATE_ESTIMATE" in expected["fraud_indicators"])
        assert ("frequent_claims" in reasons) is ("FREQUENT_CLAIMS" in expected["fraud_indicators"])
        assert (expected["risk_level"] != "LOW") is bool(expected["fraud_indicators"])
        assert (expected["covered"] is None) is (expected["coverage_result"] == "UNDETERMINED")
        if expected["covered"] is None:
            assert "insufficient_evidence_for_exclusion" in reasons


def test_stages_that_are_never_reached_have_no_expected_agent_results():
    for claim in CLAIMS:
        expected = claim["expected"]
        if not expected["policy_active"]:
            assert expected["coverage_result"] == "NOT_EVALUATED"
            assert expected["covered"] is None and expected["assessment"] is None
            assert expected["risk_level"] is None and expected["acceptable_risk_levels"] == []
            assert expected["decision"] == "AUTO_REJECT"


def test_stp_denominator_is_explicit():
    eligible = [c["claim_id"] for c in CLAIMS if c["expected"]["stp_eligible"]]
    stp = [c["claim_id"] for c in CLAIMS if c["category"] == "STP_NORMAL"]
    assert eligible == stp
    for claim in CLAIMS:
        assert claim["expected"]["stp_eligible"] is (claim["expected"]["decision"] == "AUTO_APPROVE")


def test_dataset_includes_review_cases_for_unclear_evidence():
    unclear = [c for c in CLAIMS if c["expected"]["coverage_result"] == "UNDETERMINED"]
    assert unclear and all(c["expected"]["decision"] == "ESCALATE_ADJUSTER" for c in unclear)


# ------------------------------------------------------------------ generator

def test_generator_reproduces_the_committed_pdfs(tmp_path):
    spec = importlib.util.spec_from_file_location("generate_estimates", ROOT / "scripts/generate_estimates.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    hashes = module.generate(tmp_path)
    committed = {path.relative_to(ESTIMATES).as_posix(): sha256(path) for path in ESTIMATES.rglob("*.pdf")}
    assert hashes == committed


# ------------------------------------------------------------------ AS-IS baseline

BASELINE_COLUMNS = [
    "claim_id", "category", "session_order", "evaluator", "session_date",
    "active_time_seconds", "manual_steps", "manual_policy_valid", "manual_covered",
    "manual_articles", "manual_repair_total_eur", "manual_fraud_indicators",
    "manual_decision", "mistakes", "mistake_details", "notes",
]
MEASURED_COLUMNS = ["active_time_seconds", "manual_steps", "manual_decision"]


def baseline_rows() -> list[dict]:
    with open(ROOT / "data/as_is_baseline.csv", newline="", encoding="utf-8") as file:
        reader = csv.DictReader(file)
        assert reader.fieldnames == BASELINE_COLUMNS
        return list(reader)


def test_as_is_baseline_covers_ten_representative_claims():
    rows = baseline_rows()
    assert len(rows) == 10
    ids = [row["claim_id"] for row in rows]
    assert len(set(ids)) == 10 and set(ids) <= set(BY_ID)
    for row in rows:
        assert row["category"] == BY_ID[row["claim_id"]]["category"]
    categories = {row["category"] for row in rows}
    assert {"STP_NORMAL", "HIGH_VALUE", "EXCLUSION_OR_EXPIRED", "FRAUD_RISK", "INVALID_PDF"} <= categories


def test_as_is_baseline_values_are_measured_or_empty():
    for row in baseline_rows():
        filled = [bool(row[column].strip()) for column in MEASURED_COLUMNS]
        # A row is either still unmeasured (all empty) or completely recorded.
        assert all(filled) or not any(filled), row["claim_id"]
        if all(filled):
            assert int(row["active_time_seconds"]) > 0
            assert int(row["manual_steps"]) > 0
            assert row["manual_decision"] in {"APPROVE", "REJECT", "ESCALATE"}
