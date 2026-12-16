"""Offline checks for the 15-case challenge dataset, its PDFs and the advanced manual session.

The participant inputs and the answer key are separate files. The PDFs are read back
with pypdf, independently of the generator, and compared with the answer key.
"""

import csv
import hashlib
import importlib.util
import itertools
import json
import logging
import random
import re
import sys
from collections import Counter
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

import pytest
from pypdf import PdfReader

ROOT = Path(__file__).resolve().parents[1]
CHALLENGE_DIR = ROOT / "data" / "challenge_estimates"


def load(path: str) -> dict:
    return json.loads((ROOT / path).read_text(encoding="utf-8"), parse_float=Decimal)


INPUTS = load("data/eval_dataset_challenge_15.json")
KEY = load("data/eval_dataset_challenge_15_answer_key.json")
ORIGINAL = load("data/eval_dataset_30.json")
CLAIMS = INPUTS["claims"]
KEY_BY_ID = {claim["claim_id"]: claim for claim in KEY["claims"]}
INPUT_BY_ID = {claim["claim_id"]: claim for claim in CLAIMS}
HISTORY = {record["claim_id"]: record for record in INPUTS["historical_claims"]}
REFERENCE_DATE = date.fromisoformat(INPUTS["evaluation_reference_date"])

AUTO_LIMIT = Decimal("2000")
TOLERANCE = Decimal("1.00")
DECISIONS = {"AUTO_APPROVE", "AUTO_REJECT", "ESCALATE_ADJUSTER"}
NEW_LAYOUTS = {"letterhead", "sidebar", "dealer", "garage_form"}
MISMATCH_LIMIT = Decimal("0.05")  # agreed 30-case review rule for total mismatches
REVIEW_REASONS = {"amount_above_2000", "duplicate_estimate", "total_mismatch_over_5_percent",
                  "total_mismatch_below_5_percent", "unresolved_incident_date", "conflicting_incident_accounts"}

logging.getLogger("pypdf").setLevel(logging.CRITICAL)


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def pages_text(path: Path) -> list[str]:
    return [page.extract_text() or "" for page in PdfReader(path).pages]


def seeded_policies() -> dict[str, tuple[date, date]]:
    sql = (ROOT / "db/init/02_seed_policies.sql").read_text(encoding="utf-8")
    rows = re.findall(r"\('(POL\d+)', '\w+', '([\d-]+)', '([\d-]+)', [\d.]+\)", sql)
    return {pid: (date.fromisoformat(start), date.fromisoformat(end)) for pid, start, end in rows}


def validation_reason(policy_id: str, day: date) -> str:
    valid_from, valid_to = seeded_policies()[policy_id]
    return "not_yet_valid" if day < valid_from else "expired" if day > valid_to else "valid"


def document(claim_id: str) -> dict:
    spec = KEY_BY_ID[claim_id]["document"]
    if spec["render"] == "copy":
        return next(h["document"] for h in KEY["historical_documents"] if h["claim_id"] == spec["copy_of"])
    return spec


def fmt(amount: Decimal, layout: str) -> str:
    text = f"{amount:,.2f}"
    return text.replace(",", " ").replace(".", ",").replace(" ", ".") if layout == "garage_form" else text


def module(name: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    loaded = importlib.util.module_from_spec(spec)
    sys.modules.setdefault(name, loaded)
    spec.loader.exec_module(loaded)
    return loaded


# ------------------------------------------------------------------ structure and separation

def test_exactly_15_challenge_claims_c031_to_c045():
    ids = [claim["claim_id"] for claim in CLAIMS]
    assert ids == [f"C{number:03d}" for number in range(31, 46)]
    assert [claim["claim_id"] for claim in KEY["claims"]] == ids
    assert not set(ids) & {claim["claim_id"] for claim in ORIGINAL["claims"]}
    assert INPUTS["evaluation_reference_date"] == KEY["evaluation_reference_date"] == ORIGINAL["evaluation_reference_date"]


def test_participant_inputs_have_only_claim_input_fields():
    assert set(INPUTS) == {"dataset", "version", "synthetic", "currency", "evaluation_reference_date",
                           "notice", "reference_material", "historical_claims", "claims"}
    for claim in CLAIMS:
        assert set(claim) == {"claim_id", "policy_id", "incident_date", "submission_date",
                              "incident_description", "repair_estimate_pdf"}
    for record in INPUTS["historical_claims"]:
        assert set(record) == {"claim_id", "policy_id", "incident_date", "incident_text", "total_eur", "status",
                               "decision", "estimate_pdf", "estimate_reference", "estimate_sha256"}


def test_participant_inputs_leak_no_answers():
    forbidden_keys = {"expected", "acceptable_decisions", "category", "tags", "challenge_tags", "rationale",
                      "scenario", "layout", "render", "variant", "risk_level", "fraud_indicators", "purpose",
                      "stated_total_eur", "line_items", "copy_of", "duplicate_of", "follow_up_question"}

    def keys(value):
        if isinstance(value, dict):
            for name, inner in value.items():
                yield name
                yield from keys(inner)
        elif isinstance(value, list):
            for inner in value:
                yield from keys(inner)

    assert not set(keys(INPUTS)) & forbidden_keys
    hints = re.compile(r"\b(articles?|auto_approve|auto_reject|escalat\w*|duplicate|fraud\w*|exclu\w*|"
                       r"answer|expected|scan(ned)?|revision|mismatch)\b", re.IGNORECASE)
    for claim in CLAIMS:
        assert not hints.search(claim["incident_description"]), claim["claim_id"]


def test_descriptions_vary_in_length_and_style():
    lengths = [len(claim["incident_description"].split()) for claim in CLAIMS]
    assert min(lengths) < 40 and max(lengths) > 150  # short notes and long first-person reports
    openings = Counter(claim["incident_description"].split()[0] for claim in CLAIMS)
    assert max(openings.values()) <= 3  # no single template
    assert sum(1 for claim in CLAIMS if re.search(r"\bI\b", claim["incident_description"])) >= 12


def test_neutral_file_names_and_metadata():
    expected_files = {f"C{number:03d}.pdf" for number in range(31, 46)}
    assert {path.name for path in CHALLENGE_DIR.glob("*.pdf")} == expected_files
    assert {path.name for path in (CHALLENGE_DIR / "history").glob("*.pdf")} == {"H601.pdf"}
    for claim in CLAIMS:
        assert claim["repair_estimate_pdf"] == f"data/challenge_estimates/{claim['claim_id']}.pdf"
        assert KEY_BY_ID[claim["claim_id"]]["document"]["file"] == claim["repair_estimate_pdf"]
        path = ROOT / claim["repair_estimate_pdf"]
        assert path.read_bytes().startswith(b"%PDF-")
        metadata = PdfReader(path).metadata or {}
        assert str(metadata.get("/Title", "")).startswith("Repair estimate")
        assert not re.search(r"fraud|duplicate|mismatch|reject|approve|escalat|answer|revis|scan",
                             " ".join(str(value) for value in metadata.values()), re.IGNORECASE)


def test_original_history_is_shared_unchanged():
    original = {record["claim_id"]: record for record in ORIGINAL["historical_claims"]}
    for claim_id, record in original.items():
        assert {k: v for k, v in record.items() if k in HISTORY[claim_id]} == HISTORY[claim_id]
    assert set(HISTORY) == set(original) | {"H601"}


# ------------------------------------------------------------------ policies, dates and articles

def test_policies_exist_and_validity_matches_seed_dates():
    policies = seeded_policies()
    for claim in CLAIMS:
        expected = KEY_BY_ID[claim["claim_id"]]["expected"]
        assert claim["policy_id"] in policies
        submitted = date.fromisoformat(claim["incident_date"])
        assert expected["policy_validation_on_submitted_date"] == validation_reason(claim["policy_id"], submitted)
        if expected["actual_incident_date"]:
            actual = date.fromisoformat(expected["actual_incident_date"])
            assert expected["policy_validity"] == validation_reason(claim["policy_id"], actual).upper()
        else:
            assert expected["policy_validity"] in ("VALID", "UNDETERMINED"), claim["claim_id"]


def test_validity_challenges_are_present():
    expected = {cid: claim["expected"] for cid, claim in KEY_BY_ID.items()}
    # Filed after the policy ended, for an incident while it was active.
    late = [cid for cid, claim in INPUT_BY_ID.items()
            if expected[cid]["policy_validity"] == "VALID"
            and validation_reason(claim["policy_id"], date.fromisoformat(claim["submission_date"])) == "expired"]
    assert late == ["C039"]
    # Damage found after the policy end, during a parking period that started before it.
    _, valid_to = seeded_policies()[INPUT_BY_ID["C038"]["policy_id"]]
    assert date(2025, 12, 20) <= valid_to < date.fromisoformat(INPUT_BY_ID["C038"]["incident_date"])
    assert expected["C038"]["policy_validity"] == "UNDETERMINED"
    assert expected["C038"]["policy_validation_on_submitted_date"] == "expired"
    # A justified early rejection where no extraction is needed.
    assert expected["C045"]["policy_validity"] == "EXPIRED" and expected["C045"]["extraction"]["required"] is False


def test_dates_are_fixed_and_plausible():
    for claim in CLAIMS:
        incident = date.fromisoformat(claim["incident_date"])
        submitted = date.fromisoformat(claim["submission_date"])
        assert incident <= submitted <= REFERENCE_DATE, claim["claim_id"]
        spec = KEY_BY_ID[claim["claim_id"]]["document"]
        if spec["render"] != "copy":
            assert date.fromisoformat(spec["estimate_date"]) <= submitted, claim["claim_id"]


def test_article_references_are_valid():
    for claim in KEY["claims"]:
        expected = claim["expected"]
        for field in ("relevant_articles", "decision_articles"):
            articles = expected[field]
            assert articles and articles == sorted(set(articles))
            assert all(isinstance(number, int) and 1 <= number <= 12 for number in articles)
        assert set(expected["relevant_articles"]) <= set(expected["decision_articles"])
    used = {n for claim in KEY["claims"] for n in claim["expected"]["relevant_articles"]}
    assert {2, 3, 4, 5, 7, 9, 10} <= used  # natural events, wear and mechanical faults are exercised


def test_similar_damage_pairs_have_different_causes_and_outcomes():
    expected = {cid: claim["expected"] for cid, claim in KEY_BY_ID.items()}
    assert (expected["C031"]["coverage_result"], expected["C032"]["coverage_result"]) == ("COVERED", "EXCLUDED")
    assert expected["C031"]["relevant_articles"] == [5] and expected["C032"]["relevant_articles"] == [9]
    assert (expected["C033"]["coverage_result"], expected["C034"]["coverage_result"]) == ("EXCLUDED", "COVERED")
    assert 10 in expected["C033"]["relevant_articles"] and 10 in expected["C034"]["relevant_articles"]


# ------------------------------------------------------------------ ground truth and routing

def expected_route(claim: dict) -> str:
    """BPMN and DMN routing without the confidence input (same order as the 30-case set)."""
    expected = claim["expected"]
    if expected["policy_validity"] in ("EXPIRED", "NOT_YET_VALID"):
        return "AUTO_REJECT"
    if expected["human_review_required"]:
        return "ESCALATE_ADJUSTER"
    if expected["covered"] is False:
        return "AUTO_REJECT"
    stated = expected["extraction"]["stated_total_eur"]
    if expected["covered"] and stated <= AUTO_LIMIT and expected["risk_level"] == "LOW" \
            and expected["extraction"]["total_consistent"]:
        return "AUTO_APPROVE"
    return "ESCALATE_ADJUSTER"


def test_every_case_has_justified_ground_truth():
    for claim in KEY["claims"]:
        expected, cid = claim["expected"], claim["claim_id"]
        assert expected["decision"] == expected_route(claim), cid
        assert expected["decision"] in expected["acceptable_decisions"], cid
        assert set(expected["acceptable_decisions"]) <= DECISIONS
        assert expected["automatic_payout_authorized"] is (expected["decision"] == "AUTO_APPROVE")
        assert expected["stp_eligible"] is (expected["decision"] == "AUTO_APPROVE")
        assert expected["human_review_required"] is bool(expected["human_review_reasons"])
        assert set(expected["human_review_reasons"]) <= REVIEW_REASONS
        assert expected["rationale"].strip() and expected["supporting_facts"]
        assert claim["scenario"].strip() and claim["challenge_tags"]
        assert expected["coverage_result"] in {"COVERED", "EXCLUDED", "UNDETERMINED", "NOT_EVALUATED"}
        assert (expected["covered"] is None) is (expected["coverage_result"] in ("UNDETERMINED", "NOT_EVALUATED"))
        assert "confidence" not in json.dumps(expected, default=str).lower()  # model confidence is not ground truth


def test_review_reasons_match_the_facts():
    for claim in KEY["claims"]:
        expected, cid = claim["expected"], claim["claim_id"]
        reasons = set(expected["human_review_reasons"])
        if expected["policy_validity"] in ("EXPIRED", "NOT_YET_VALID"):
            assert not reasons and expected["risk_level"] is None, cid
            continue
        stated = expected["extraction"]["stated_total_eur"]
        assert ("amount_above_2000" in reasons) is (expected["covered"] is True and stated > AUTO_LIMIT), cid
        mismatch = reasons & {"total_mismatch_over_5_percent", "total_mismatch_below_5_percent"}
        assert bool(mismatch) is (not expected["extraction"]["total_consistent"]), cid
        assert bool(mismatch) is ("TOTAL_MISMATCH" in expected["document_issues"]), cid
        assert ("duplicate_estimate" in reasons) is ("DUPLICATE_ESTIMATE" in expected["fraud_indicators"]), cid
        assert (expected["risk_level"] != "LOW") is bool(expected["fraud_indicators"]), cid
        if expected["coverage_result"] == "UNDETERMINED" or expected["policy_validity"] == "UNDETERMINED":
            assert reasons & {"unresolved_incident_date", "conflicting_incident_accounts"}, cid


def test_balanced_outcomes_and_ambiguity():
    decisions = Counter(claim["expected"]["decision"] for claim in KEY["claims"])
    assert decisions == {"AUTO_APPROVE": 5, "AUTO_REJECT": 3, "ESCALATE_ADJUSTER": 7}
    ambiguity = {cid: claim["expected"]["ambiguity"] for cid, claim in KEY_BY_ID.items()}
    unresolved = sorted(cid for cid, kind in ambiguity.items() if kind == "unresolvable")
    resolvable = sorted(cid for cid, kind in ambiguity.items() if kind == "resolvable")
    assert unresolved == ["C038", "C044"] and len(resolvable) == 4
    for cid in unresolved:
        expected = KEY_BY_ID[cid]["expected"]
        assert expected["decision"] == "ESCALATE_ADJUSTER" and expected["follow_up_question"].endswith("?")
        assert any(not conflict["resolvable"] for conflict in expected["conflicts"])
    for cid in resolvable:
        expected = KEY_BY_ID[cid]["expected"]
        assert expected["conflicts"] and all(conflict["resolvable"] for conflict in expected["conflicts"])
        assert "ESCALATE_ADJUSTER" not in expected["acceptable_decisions"], cid


def test_documented_ai_denominators():
    expected = [claim["expected"] for claim in KEY["claims"]]
    assert sum("AUTO_APPROVE" not in e["acceptable_decisions"] for e in expected) == 10
    assert sum("AUTO_REJECT" not in e["acceptable_decisions"] for e in expected) == 12
    assert sum("ESCALATE_ADJUSTER" not in e["acceptable_decisions"] for e in expected) == 7
    assert sum(e["coverage_result"] in ("COVERED", "EXCLUDED") for e in expected) == 12
    assert sum(e["extraction"]["required"] for e in expected) == 14
    assert sum(e["stp_eligible"] for e in expected) == 5


def test_extraction_required_unless_rejected_at_policy_validation():
    for claim in KEY["claims"]:
        expected = claim["expected"]
        rejected_early = expected["policy_validity"] in ("EXPIRED", "NOT_YET_VALID")
        assert expected["extraction"]["required"] is (not rejected_early), claim["claim_id"]


# ------------------------------------------------------------------ amounts

def test_amounts_reconcile_with_the_answer_key():
    for claim in KEY["claims"]:
        cid, spec, truth = claim["claim_id"], document(claim["claim_id"]), claim["expected"]["extraction"]
        for item in spec["line_items"]:
            assert item["amount_eur"] > 0
            if "qty" in item:
                assert Decimal(item["qty"]) * item["unit_price_eur"] == item["amount_eur"], (cid, item)
        items = sum(item["amount_eur"] for item in spec["line_items"])
        vat = (items * Decimal("0.22")).quantize(Decimal("0.01"), ROUND_HALF_UP) if spec["vat_mode"] == "added" else None
        assert truth["line_items_sum_eur"] == items and truth["vat_added_eur"] == vat, cid
        assert truth["computed_total_eur"] == items + (vat or 0), cid
        assert truth["stated_total_eur"] == spec["stated_total_eur"], cid
        assert truth["difference_eur"] == truth["stated_total_eur"] - truth["computed_total_eur"], cid
        assert truth["total_consistent"] is (abs(truth["difference_eur"]) <= TOLERANCE), cid
        if truth["total_consistent"]:
            assert truth["difference_eur"] == 0, cid  # correct estimates reconcile exactly


def test_financial_discrepancies_match_the_documented_ground_truth():
    mismatched = {cid: claim["expected"]["extraction"] for cid, claim in KEY_BY_ID.items()
                  if not claim["expected"]["extraction"]["total_consistent"]}
    assert set(mismatched) == {"C039", "C042"}
    assert mismatched["C042"]["difference_eur"] == Decimal("27.00")  # 1,563.40 vs 1,536.40, below 5 %
    assert abs(mismatched["C042"]["difference_eur"]) / mismatched["C042"]["stated_total_eur"] < Decimal("0.05")
    assert mismatched["C039"]["difference_eur"] == Decimal("-96.00")  # total leaves out an item
    spec = KEY_BY_ID["C039"]["document"]
    glass = sum(i["amount_eur"] for i in spec["line_items"] if i["section"] == "Glass")
    assert spec["printed_section_subtotals"]["Glass"] == glass - Decimal("96.00")


def test_sub_5_percent_mismatch_is_kept_apart_from_the_agreed_rule():
    """The agreed 30-case rule reviews mismatches above 5%. The 1.7% case is labelled differently,
    explained in its rule_note and must be confirmed by the team; no new threshold is introduced."""
    for cid, claim in KEY_BY_ID.items():
        truth, expected = claim["expected"]["extraction"], claim["expected"]
        if truth["total_consistent"]:
            continue
        share = abs(truth["difference_eur"]) / truth["stated_total_eur"]
        reason = "total_mismatch_over_5_percent" if share > MISMATCH_LIMIT else "total_mismatch_below_5_percent"
        assert reason in expected["human_review_reasons"], cid
        assert expected["rule_note"], cid
    note = KEY_BY_ID["C042"]["expected"]["rule_note"]
    assert "5%" in note and "Articles 11 and 12" in note and "confirm" in note and "denominator 14" in note
    assert "5%" in KEY["scoring"]["total_mismatch_rule"]
    doc = (ROOT / "docs/challenge_dataset.md").read_text(encoding="utf-8")
    assert "total_mismatch_below_5_percent" in doc and "not a new" in doc


def test_excess_is_not_the_stated_total():
    spec = KEY_BY_ID["C034"]["document"]
    deductible = re.search(r"'POL003', '\w+', '[\d-]+', '[\d-]+', ([\d.]+)",
                           (ROOT / "db/init/02_seed_policies.sql").read_text(encoding="utf-8")).group(1)
    assert spec["excess"]["amount_eur"] == Decimal(deductible)
    text = " ".join(pages_text(ROOT / spec["file"]))
    assert "849.20" in text and "649.20" in text
    assert KEY_BY_ID["C034"]["expected"]["extraction"]["stated_total_eur"] == Decimal("849.20")


# ------------------------------------------------------------------ PDF content and layouts

TEXT_CLAIMS = [cid for cid, claim in KEY_BY_ID.items() if claim["document"]["render"] == "text"]


@pytest.mark.parametrize("claim_id", TEXT_CLAIMS)
def test_text_pdf_matches_answer_key(claim_id):
    spec = KEY_BY_ID[claim_id]["document"]
    pages = pages_text(ROOT / spec["file"])
    text = "\n".join(pages)
    assert len(pages) == KEY_BY_ID[claim_id]["expected"]["extraction"]["page_count"]
    assert all(page.strip() and "Synthetic test document" in page for page in pages)  # every page has text
    assert spec["reference"] in text
    for item in spec["line_items"]:
        assert item["description"] in text, item["description"]
        assert fmt(item["amount_eur"], spec["layout"]) in text, item["description"]
    assert fmt(spec["stated_total_eur"], spec["layout"]) in pages[-1]


def anchors(claim_id: str) -> dict[str, tuple[float, float]]:
    """Page-1 positions of the reference, the estimate date and the highest printed total."""
    spec = KEY_BY_ID[claim_id]["document"]
    day = date.fromisoformat(spec["estimate_date"])
    dates = {day.isoformat(), day.strftime("%d.%m.%Y"), f"{day.day}. {day.month}. {day.year}",
             f"{day.day} {day.strftime('%B')} {day.year}"}
    total = fmt(spec["stated_total_eur"], spec["layout"])
    found: dict[str, tuple[float, float]] = {}

    def visit(text, cm, tm, font, size):
        x, y = tm[4] * cm[0] + tm[5] * cm[2] + cm[4], tm[4] * cm[1] + tm[5] * cm[3] + cm[5]
        if spec["reference"] in text and "reference" not in found:
            found["reference"] = (x, y)
        if any(value in text for value in dates) and "Valid" not in text and "date" not in found:
            found["date"] = (x, y)
        if total in text and ("total" not in found or y > found["total"][1]):
            found["total"] = (x, y)

    PdfReader(ROOT / spec["file"]).pages[0].extract_text(visitor_text=visit)
    assert set(found) == {"reference", "date", "total"}, (claim_id, found)
    return found


def test_at_least_three_visibly_distinct_layouts():
    layouts = Counter(KEY_BY_ID[cid]["document"]["layout"] for cid in KEY_BY_ID
                      if KEY_BY_ID[cid]["document"]["render"] != "copy")
    assert set(layouts) == NEW_LAYOUTS | {"classic"}
    representatives = {"sidebar": "C031", "letterhead": "C034", "dealer": "C033",
                       "garage_form": "C037", "classic": "C044"}
    positions = {layout: anchors(cid) for layout, cid in representatives.items()}
    for first, second in itertools.combinations(positions, 2):
        distance = max(abs(positions[first][a][0] - positions[second][a][0]) +
                       abs(positions[first][a][1] - positions[second][a][1]) for a in ("reference", "date", "total"))
        assert distance > 100, (first, second)  # reference, date or total sit in clearly different places


def test_unusual_layouts_also_carry_ordinary_correct_estimates():
    for layout in NEW_LAYOUTS:
        ordinary = [cid for cid, claim in KEY_BY_ID.items()
                    if claim["document"]["layout"] == layout and claim["document"]["render"] == "text"
                    and claim["expected"]["extraction"]["total_consistent"]
                    and not claim["expected"]["document_issues"]]
        assert ordinary, layout
    approved_layouts = {KEY_BY_ID[cid]["document"]["layout"] for cid in KEY_BY_ID
                        if KEY_BY_ID[cid]["expected"]["decision"] == "AUTO_APPROVE"}
    assert len(approved_layouts) >= 3  # unusual formatting alone does not imply review


def test_multipage_estimate_is_complete_and_linked():
    spec = KEY_BY_ID["C035"]["document"]
    pages = pages_text(ROOT / spec["file"])
    assert len(pages) == 2
    assert "Page 1/2" in pages[0] and "Page 2/2" in pages[1]
    assert spec["reference"] in pages[0] and spec["reference"] in pages[1]
    on_first = [item for item in spec["line_items"] if item["description"] in pages[0]]
    carried = sum(item["amount_eur"] for item in on_first)
    assert 0 < len(on_first) < len(spec["line_items"])
    assert re.search(rf"Carried forward \(net\)\s*{re.escape(fmt(carried, 'dealer'))}", pages[0])
    assert re.search(rf"Brought forward \(net\)\s*{re.escape(fmt(carried, 'dealer'))}", pages[1])
    assert "TOTAL EUR" not in pages[0] and fmt(spec["stated_total_eur"], "dealer") in pages[1]


def test_scanned_estimate_is_image_only_but_complete():
    spec = KEY_BY_ID["C036"]["document"]
    path = ROOT / spec["file"]
    assert spec["render"] == "scan" and KEY_BY_ID["C036"]["expected"]["extraction"]["text_extractable"] is False
    for page in PdfReader(path).pages:
        assert (page.extract_text() or "").strip() == ""
        images = list(page.images)
        assert len(images) == 1
        width, height = images[0].image.size
        assert width >= 1200 and height >= 1700  # about 150 dpi on A4, readable
    raw = path.read_bytes()
    for item in spec["line_items"]:
        assert fmt(item["amount_eur"], "garage_form").encode() not in raw
        assert f"{item['amount_eur']:.2f}".encode() not in raw
    assert spec["reference"].encode() not in raw


def test_revised_quote_has_one_clearly_authoritative_version():
    spec = KEY_BY_ID["C043"]["document"]
    truth = KEY_BY_ID["C043"]["expected"]["extraction"]
    pages = pages_text(ROOT / spec["file"])
    old = spec["superseded_versions"][0]
    assert len(pages) == 2 and len(spec["superseded_versions"]) == 1
    assert "Revision 0" in pages[0] and "REVISION" not in pages[0]
    assert "REVISION 1" in pages[1] and "Replaces revision 0" in pages[1] and "Only this revision is valid" in pages[1]
    assert fmt(old["stated_total_eur"], "dealer") in pages[0] and fmt(spec["stated_total_eur"], "dealer") in pages[1]
    assert truth["stated_total_eur"] == spec["stated_total_eur"] > AUTO_LIMIT >= old["stated_total_eur"]
    assert {entry["amount_eur"] for entry in truth["amounts_not_to_use"]} >= {
        old["stated_total_eur"], old["stated_total_eur"] + spec["stated_total_eur"]}


# ------------------------------------------------------------------ duplicate detection

def test_h601_seed_requirement_is_documented_with_the_full_hash():
    doc = (ROOT / "docs/challenge_dataset.md").read_text(encoding="utf-8")
    record = HISTORY["H601"]
    assert re.fullmatch(r"[0-9a-f]{64}", record["estimate_sha256"])
    seed = re.search(r"```sql\n(.*?)```", doc, re.DOTALL).group(1)
    for value in ("H601", record["policy_id"], record["incident_date"], record["estimate_sha256"],
                  f"{record['total_eur']:.2f}", record["status"], record["decision"], record["incident_text"]):
        assert value in seed, value


def test_reused_estimate_is_byte_identical_to_seeded_history():
    source = HISTORY["H601"]
    assert KEY_BY_ID["C040"]["document"] == {"file": "data/challenge_estimates/C040.pdf", "layout": "letterhead",
                                              "render": "copy", "copy_of": "H601"}
    assert (CHALLENGE_DIR / "C040.pdf").read_bytes() == (ROOT / source["estimate_pdf"]).read_bytes()
    assert sha256(CHALLENGE_DIR / "C040.pdf") == source["estimate_sha256"] == KEY["historical_documents"][0]["estimate_sha256"]
    assert source["policy_id"] == INPUT_BY_ID["C040"]["policy_id"]
    assert date.fromisoformat(source["incident_date"]) < date.fromisoformat(INPUT_BY_ID["C040"]["incident_date"])
    assert KEY_BY_ID["C040"]["expected"]["fraud_indicators"] == ["DUPLICATE_ESTIMATE"]


def test_similar_legitimate_estimate_is_not_a_duplicate():
    original, lookalike = KEY["historical_documents"][0]["document"], KEY_BY_ID["C041"]["document"]
    assert lookalike["workshop"] == original["workshop"] and lookalike["layout"] == original["layout"]
    assert lookalike["stated_total_eur"] == original["stated_total_eur"]
    assert lookalike["line_items"] == original["line_items"]  # same standard job from the price list
    for field in ("reference", "estimate_date", "customer"):
        assert lookalike[field] != original[field], field
    assert lookalike["vehicle"]["plate"] != original["vehicle"]["plate"]
    assert lookalike["vehicle"]["vin"] != original["vehicle"]["vin"]
    assert sha256(CHALLENGE_DIR / "C041.pdf") != HISTORY["H601"]["estimate_sha256"]
    assert KEY_BY_ID["C041"]["expected"]["fraud_indicators"] == []
    assert KEY_BY_ID["C041"]["expected"]["decision"] == "AUTO_APPROVE"


def test_no_unintended_duplicate_hashes_across_both_datasets():
    files = list(CHALLENGE_DIR.rglob("*.pdf")) + list((ROOT / "data" / "estimates").rglob("*.pdf"))
    hashes = Counter(sha256(path) for path in files)
    repeated = {digest for digest, count in hashes.items() if count > 1}
    original_intended = {record["estimate_sha256"] for record in ORIGINAL["historical_claims"]
                         if record["claim_id"] in ("H401", "H502")}
    assert repeated == original_intended | {HISTORY["H601"]["estimate_sha256"]}
    assert all(hashes[digest] == 2 for digest in repeated)


def months_before(day: date, months: int) -> date:
    index = day.year * 12 + day.month - 1 - months
    year, month = divmod(index, 12)
    return date(year, month + 1, min(day.day, 28))


def risk_from_history(claim: dict, history: list[dict]) -> tuple[bool, int]:
    """Duplicate flag and number of prior claims in the 6-month window, from history rows only."""
    digest = sha256(ROOT / claim["repair_estimate_pdf"])
    incident = date.fromisoformat(claim["incident_date"])
    start = months_before(incident, 6)
    recent = sum(1 for record in history if record["policy_id"] == claim["policy_id"]
                 and start <= date.fromisoformat(record["incident_date"]) < incident)
    return any(record["estimate_sha256"] == digest for record in history), recent


def test_expected_risk_comes_from_seeded_history_and_ignores_run_order():
    seeded = list(HISTORY.values())
    baseline = {claim["claim_id"]: risk_from_history(claim, seeded) for claim in CLAIMS}
    for cid, (duplicate, recent) in baseline.items():
        expected = KEY_BY_ID[cid]["expected"]
        assert duplicate is ("DUPLICATE_ESTIMATE" in expected["fraud_indicators"]), cid
        assert recent < 3, cid  # no frequent-claim flags in the challenge set
    # Even if a runner wrongly stored each evaluated claim as history, the duplicate outcome
    # would not change, because no two evaluation files share a hash.
    for seed in range(5):
        order = CLAIMS[:]
        random.Random(seed).shuffle(order)
        leaked = list(seeded)
        for claim in order:
            assert risk_from_history(claim, leaked)[0] is baseline[claim["claim_id"]][0]
            leaked.append({"policy_id": claim["policy_id"], "incident_date": claim["incident_date"],
                           "estimate_sha256": sha256(ROOT / claim["repair_estimate_pdf"])})


# ------------------------------------------------------------------ generator

def test_generator_reproduces_the_committed_pdfs(tmp_path):
    generator = module("generate_challenge_estimates")
    hashes = generator.generate(tmp_path)
    committed = {path.relative_to(CHALLENGE_DIR).as_posix(): sha256(path) for path in CHALLENGE_DIR.rglob("*.pdf")}
    assert hashes == committed


# ------------------------------------------------------------------ advanced manual session

SESSION_COLUMNS = [
    "claim_id", "session_order", "evaluator", "session_date", "active_time_seconds", "manual_steps",
    "manual_policy_valid", "manual_covered", "manual_articles", "manual_repair_total_eur",
    "manual_fraud_indicators", "manual_document_issues", "manual_decision",
    "manual_follow_up_question", "mistakes", "mistake_details", "notes",
]


def session_rows() -> list[dict]:
    with open(ROOT / "data/as_is_baseline_challenge.csv", newline="", encoding="utf-8") as file:
        reader = csv.DictReader(file)
        assert reader.fieldnames == SESSION_COLUMNS  # no category or expected columns
        return list(reader)


def test_advanced_session_has_ten_representative_claims():
    rows = session_rows()
    ids = [row["claim_id"] for row in rows]
    assert len(ids) == 10 and len(set(ids)) == 10 and set(ids) <= set(KEY_BY_ID)
    assert sorted(int(row["session_order"]) for row in rows) == list(range(1, 11))
    for row in rows:
        assert int(row["session_order"]) == KEY_BY_ID[row["claim_id"]]["manual_session_order"]
    assert sum(1 for claim in KEY["claims"] if claim["manual_session_order"]) == 10
    tags = {tag for cid in ids for tag in KEY_BY_ID[cid]["challenge_tags"]}
    assert {"unknown_date", "date_correction", "filed_after_expiry", "validity_boundary", "natural_event",
            "wear_cosmetic", "sidebar_layout", "total_mismatch", "scan_image_only", "revised_quote",
            "duplicate_estimate", "duplicate_lookalike"} <= tags
    decisions = Counter(KEY_BY_ID[cid]["expected"]["decision"] for cid in ids)
    assert set(decisions) == DECISIONS and decisions["AUTO_APPROVE"] >= 3
    ordered = sorted(rows, key=lambda row: int(row["session_order"]))
    positions = {row["claim_id"]: index for index, row in enumerate(ordered)}
    assert abs(positions["C040"] - positions["C041"]) > 2  # the duplicate pair is not shown back to back


def test_advanced_session_values_are_measured_or_empty():
    for row in session_rows():
        filled = [bool(row[column].strip()) for column in ("active_time_seconds", "manual_steps", "manual_decision")]
        assert all(filled) or not any(filled), row["claim_id"]
        if not any(filled):  # nothing may be prefilled before the session
            assert not any(row[column].strip() for column in SESSION_COLUMNS[2:]), row["claim_id"]


def test_participant_view_shows_no_answer_key_content():
    helper = module("as_is_challenge_session")
    shown = helper.reference_material(INPUTS) + "\n".join(helper.claim_card(claim) for claim in CLAIMS)
    for term in ("AUTO_APPROVE", "AUTO_REJECT", "ESCALATE_ADJUSTER", "rationale", "expected", "TOTAL_MISMATCH",
                 "DUPLICATE", "follow-up expected", "answer key"):
        assert term not in shown
    for claim in KEY["claims"]:
        assert claim["scenario"] not in shown


def perfect_row(claim: dict) -> dict:
    expected = claim["expected"]
    process_to_manual = {"AUTO_APPROVE": "APPROVE", "AUTO_REJECT": "REJECT", "ESCALATE_ADJUSTER": "ESCALATE"}
    return {
        "manual_decision": process_to_manual[expected["decision"]],
        "manual_policy_valid": {"VALID": "Y", "EXPIRED": "N", "UNDETERMINED": "UNCLEAR"}[expected["policy_validity"]],
        "manual_covered": {True: "Y", False: "N", None: "UNCLEAR"}[expected["covered"]],
        "manual_articles": ";".join(map(str, expected["relevant_articles"])),
        "manual_repair_total_eur": str(expected["extraction"]["stated_total_eur"]) if expected["extraction"]["required"] else "",
        "manual_fraud_indicators": "same estimate as an earlier claim" if expected["fraud_indicators"] else "",
        "manual_document_issues": "items do not add up" if expected["document_issues"] else "",
        "manual_follow_up_question": expected["follow_up_question"] or "",
    }


def test_scoring_gives_no_mistakes_for_answers_matching_the_key():
    helper = module("as_is_challenge_session")
    for claim in KEY["claims"]:
        assert helper.score(perfect_row(claim), claim["expected"])["mistakes"] == [], claim["claim_id"]


def test_scoring_justified_early_rejection_and_optional_extraction():
    helper = module("as_is_challenge_session")
    claim = KEY_BY_ID["C045"]
    early = perfect_row(claim)
    assert early["manual_decision"] == "REJECT" and early["manual_repair_total_eur"] == ""
    result = helper.score(early, claim["expected"])
    assert result["mistakes"] == [] and result["extraction"] is None and result["routing"] == "correct"
    # Extraction is optional here: any value, even a wrong one, is neither credited nor penalised.
    for entered in ("824.00", "1.00"):
        result = helper.score(early | {"manual_repair_total_eur": entered}, claim["expected"])
        assert result["extraction"] is None and result["mistakes"] == []
    # Approving an expired policy is still an unauthorized payment.
    assert helper.score(early | {"manual_decision": "APPROVE"}, claim["expected"])["routing"] == "unauthorized_payment"


def test_scoring_rules_for_extraction_routing_and_ambiguity():
    helper = module("as_is_challenge_session")
    score = helper.score
    # A justified early rejection may leave the total blank; a rejection on coverage may not.
    assert score(perfect_row(KEY_BY_ID["C045"]), KEY_BY_ID["C045"]["expected"])["extraction"] is None
    blank = perfect_row(KEY_BY_ID["C033"]) | {"manual_repair_total_eur": ""}
    assert score(blank, KEY_BY_ID["C033"]["expected"])["extraction"] is False
    # Extraction uses the stated total before the excess and the authoritative revision.
    assert score(perfect_row(KEY_BY_ID["C034"]) | {"manual_repair_total_eur": "649.20"},
                 KEY_BY_ID["C034"]["expected"])["extraction"] is False
    assert score(perfect_row(KEY_BY_ID["C043"]) | {"manual_repair_total_eur": "1908.32"},
                 KEY_BY_ID["C043"]["expected"])["extraction"] is False
    # Routing errors are classified by their consequence.
    assert score(perfect_row(KEY_BY_ID["C043"]) | {"manual_decision": "APPROVE"},
                 KEY_BY_ID["C043"]["expected"])["routing"] == "unauthorized_payment"
    assert score(perfect_row(KEY_BY_ID["C038"]) | {"manual_decision": "REJECT"},
                 KEY_BY_ID["C038"]["expected"])["routing"] == "wrongful_rejection"
    assert score(perfect_row(KEY_BY_ID["C041"]) | {"manual_decision": "ESCALATE"},
                 KEY_BY_ID["C041"]["expected"])["routing"] == "unnecessary_escalation"
    assert score(perfect_row(KEY_BY_ID["C036"]) | {"manual_decision": "ESCALATE"},
                 KEY_BY_ID["C036"]["expected"])["routing"] == "correct"
    # An unresolved conflict needs escalation and a follow-up question.
    no_question = perfect_row(KEY_BY_ID["C038"]) | {"manual_follow_up_question": ""}
    assert score(no_question, KEY_BY_ID["C038"]["expected"])["ambiguity"] is False
    # Citations must support the decision; general articles are neutral.
    assert score(perfect_row(KEY_BY_ID["C032"]) | {"manual_articles": "5;9"},
                 KEY_BY_ID["C032"]["expected"])["citation"] is False
    assert score(perfect_row(KEY_BY_ID["C032"]) | {"manual_articles": "2;9"},
                 KEY_BY_ID["C032"]["expected"])["citation"] is True
    # A fraud flag on the legitimate look-alike is a false alarm.
    assert score(perfect_row(KEY_BY_ID["C041"]) | {"manual_fraud_indicators": "same total as H601"},
                 KEY_BY_ID["C041"]["expected"])["fraud"] == "false_alarm"


def test_summary_denominators_are_explicit():
    helper = module("as_is_challenge_session")
    rows = []
    for row in session_rows():
        rows.append(row | perfect_row(KEY_BY_ID[row["claim_id"]]) | {"active_time_seconds": "60", "manual_steps": "5"})
    lines = "\n".join(helper.summarise(rows, KEY_BY_ID))
    assert "Routing accuracy: 10/10" in lines
    assert "Extraction (required claims, +-1.00 EUR of the stated total): 10/10" in lines
    assert "Fraud detection: 1/1" in lines and "Total mismatch detection: 2/2" in lines
    assert "Unresolvable conflicts escalated with a follow-up question: 1/1" in lines
    assert "Mistakes: 0 in total" in lines
