"""Helper for the advanced manual AS-IS session (10 challenge claims, see docs/as_is_challenge_session.md).

    python -s scripts/as_is_challenge_session.py session   # run or continue the timed, blinded session
    python -s scripts/as_is_challenge_session.py summary   # after all 10 rows: score against the answer key

Session mode reads only the participant inputs (data/eval_dataset_challenge_15.json),
the policy records and the terms PDF path, so the evaluator sees the same information
as the agents and nothing from the answer key. Summary mode reads the separate answer
key (data/eval_dataset_challenge_15_answer_key.json) and applies the scoring rules
from docs/challenge_dataset.md. Input prompts and the decision mapping are reused from
scripts/as_is_session.py (the first baseline), which stays unchanged.
"""

import argparse
import csv
import json
import re
import sys
import textwrap
import time
from datetime import date
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from as_is_session import AMOUNT_TOLERANCE, MANUAL_TO_PROCESS, ask  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
INPUTS = ROOT / "data" / "eval_dataset_challenge_15.json"
ANSWER_KEY = ROOT / "data" / "eval_dataset_challenge_15_answer_key.json"
BASELINE = ROOT / "data" / "as_is_baseline_challenge.csv"
SEED_SQL = ROOT / "db" / "init" / "02_seed_policies.sql"
TERMS_PDF = ROOT / "data" / "insurance_terms.pdf"

COLUMNS = [
    "claim_id", "session_order", "evaluator", "session_date", "active_time_seconds", "manual_steps",
    "manual_policy_valid", "manual_covered", "manual_articles", "manual_repair_total_eur",
    "manual_fraud_indicators", "manual_document_issues", "manual_decision",
    "manual_follow_up_question", "mistakes", "mistake_details", "notes",
]
MEASURED = ["active_time_seconds", "manual_steps", "manual_decision"]
EXPECTED_VALIDITY_ANSWER = {"VALID": "Y", "EXPIRED": "N", "NOT_YET_VALID": "N", "UNDETERMINED": "UNCLEAR"}
NEUTRAL_ARTICLES = {1, 2, 11}  # general provisions, validity and documentation never count as wrong


# ------------------------------------------------------------------ files

def load_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"), parse_float=Decimal)


def load_rows(path: Path | None = None) -> list[dict]:
    path = path or BASELINE
    with open(path, newline="", encoding="utf-8") as file:
        reader = csv.DictReader(file)
        if reader.fieldnames != COLUMNS:
            sys.exit(f"Unexpected columns in {path.name}: {reader.fieldnames}")
        return list(reader)


def save_rows(rows: list[dict], path: Path | None = None) -> None:
    with open(path or BASELINE, "w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=COLUMNS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def is_measured(row: dict) -> bool:
    return all(row[column].strip() for column in MEASURED)


# ------------------------------------------------------------------ participant view (no answer key)

def reference_material(inputs: dict) -> str:
    lines = ["REFERENCE MATERIAL (available during every case)",
             f"  Policy terms (12 articles): {TERMS_PDF.relative_to(ROOT)}",
             "  Policy table (validity dates are inclusive):",
             f"    {'policy':8} {'type':9} {'valid_from':11} {'valid_to':11} deductible_eur"]
    rows = re.findall(r"\('(POL\d+)', '(\w+)', '([\d-]+)', '([\d-]+)', ([\d.]+)\)",
                      SEED_SQL.read_text(encoding="utf-8"))
    for policy_id, kind, start, end, deductible in rows:
        lines.append(f"    {policy_id:8} {kind:9} {start:11} {end:11} {deductible}")
    lines.append("  Claim history (all earlier claims, any policy):")
    for record in inputs["historical_claims"]:
        lines.append(f"    {record['claim_id']}  {record['policy_id']}  incident {record['incident_date']}  "
                     f"total {record['total_eur']} EUR  estimate ref {record['estimate_reference']}  "
                     f"file {record['estimate_pdf']}")
        lines.append(f"          {record['incident_text']}")
    return "\n".join(lines)


def claim_card(claim: dict) -> str:
    description = textwrap.fill(claim["incident_description"], width=96,
                                initial_indent="  ", subsequent_indent="  ")
    return "\n".join([
        f"  Claim:            {claim['claim_id']}",
        f"  Policy ID:        {claim['policy_id']}",
        f"  Incident date:    {claim['incident_date']}   (date field as entered by the customer)",
        f"  Submitted on:     {claim['submission_date']}",
        f"  Estimate PDF:     {claim['repair_estimate_pdf']}",
        "  Customer's description:",
        description,
    ])


def run_session() -> None:
    inputs = load_json(INPUTS)
    claims = {claim["claim_id"]: claim for claim in inputs["claims"]}
    rows = load_rows()
    pending = sorted((row for row in rows if not is_measured(row)), key=lambda row: int(row["session_order"]))
    if not pending:
        print("All 10 challenge claims are already recorded. Run the summary mode.")
        return
    evaluator = input("Evaluator name or initials: ").strip()
    print()
    print(reference_material(inputs))
    print(f"\n{len(pending)} claims left. Timing covers only your active work on one claim.")

    for row in pending:
        claim = claims[row["claim_id"]]
        input(f"\nCase {row['session_order']} of 10 - press Enter to show the claim and START the timer...")
        started = time.perf_counter()
        print()
        print(claim_card(claim))
        input("\n  Work on the claim. When your decision is written down, press Enter to STOP the timer...")
        seconds = round(time.perf_counter() - started)
        print(f"  Active time: {seconds} s (data entry below is not timed)")

        decision = ask("Decision APPROVE/REJECT/ESCALATE", set(MANUAL_TO_PROCESS))
        row.update({
            "evaluator": evaluator,
            "session_date": date.today().isoformat(),
            "active_time_seconds": str(seconds),
            "manual_steps": ask("Number of manual steps (see the step definition)", kind="count"),
            "manual_policy_valid": ask("Policy valid on the date the incident happened? Y/N/UNCLEAR",
                                       {"Y", "N", "UNCLEAR"}),
            "manual_covered": ask("Covered? Y/N/UNCLEAR/NOT_CHECKED", {"Y", "N", "UNCLEAR", "NOT_CHECKED"}),
            "manual_articles": ask("Articles you relied on, separated by ';' (e.g. 3;12)"),
            "manual_repair_total_eur": ask("Stated estimate total in EUR (empty only if you rejected "
                                           "because the policy was not valid, or no total exists)", kind="amount"),
            "manual_fraud_indicators": ask("Fraud indicators noticed (empty if none)"),
            "manual_document_issues": ask("Problems in the estimate document noticed (empty if none)"),
            "manual_decision": decision,
            "manual_follow_up_question": ask("Follow-up question you would ask (empty if none)")
            if decision == "ESCALATE" else "",
            "notes": ask("Notes (interruptions, difficulties; optional)"),
        })
        save_rows(rows)
        print("  Saved.")
    print("\nSession complete. Run: python -s scripts/as_is_challenge_session.py summary")


# ------------------------------------------------------------------ scoring (answer key)

def routing_outcome(decision: str, expected: dict) -> str:
    """correct, unauthorized_payment, wrongful_rejection or unnecessary_escalation."""
    if decision in expected["acceptable_decisions"]:
        return "correct"
    return {"AUTO_APPROVE": "unauthorized_payment", "AUTO_REJECT": "wrongful_rejection",
            "ESCALATE_ADJUSTER": "unnecessary_escalation"}[decision]


def citation_correct(cited: set[int], expected: dict) -> bool:
    allowed = set(expected["decision_articles"])
    return bool(cited & allowed) and cited <= allowed | NEUTRAL_ARTICLES


def score(row: dict, expected: dict) -> dict:
    """Score one recorded manual answer. None means "not scored for this claim"."""
    decision = MANUAL_TO_PROCESS[row["manual_decision"]]
    result = {"routing": routing_outcome(decision, expected)}

    result["validity"] = row["manual_policy_valid"] == EXPECTED_VALIDITY_ANSWER[expected["policy_validity"]]

    result["coverage"] = None
    if expected["coverage_result"] in ("COVERED", "EXCLUDED"):
        answer = row["manual_covered"]
        result["coverage"] = ("unresolved" if answer in ("UNCLEAR", "NOT_CHECKED")
                              else "correct" if (answer == "Y") is expected["covered"] else "wrong")

    cited = {int(part) for part in re.findall(r"\d+", row["manual_articles"])}
    result["citation"] = citation_correct(cited, expected)

    extraction = expected["extraction"]
    result["extraction"] = None
    if extraction["required"]:
        entered = row["manual_repair_total_eur"].strip()
        result["extraction"] = bool(entered) and (
            abs(Decimal(entered) - extraction["stated_total_eur"]) <= AMOUNT_TOLERANCE)

    noticed_fraud = bool(row["manual_fraud_indicators"].strip())
    result["fraud"] = ("detected" if noticed_fraud else "missed") if expected["fraud_indicators"] else (
        "false_alarm" if noticed_fraud else None)

    noticed_document = bool(row["manual_document_issues"].strip())
    result["document_issue"] = None
    if "TOTAL_MISMATCH" in expected["document_issues"]:
        result["document_issue"] = "detected" if noticed_document else "missed"

    result["ambiguity"] = None
    if expected["ambiguity"] == "unresolvable":
        result["ambiguity"] = (decision == "ESCALATE_ADJUSTER"
                               and bool(row["manual_follow_up_question"].strip()))
    elif expected["ambiguity"] == "resolvable":
        result["ambiguity"] = result["routing"] == "correct"

    mistakes = []
    if result["routing"] != "correct":
        mistakes.append(f"decision {row['manual_decision']} ({result['routing'].replace('_', ' ')})")
    if not result["validity"]:
        mistakes.append("policy validity")
    if result["coverage"] == "wrong":
        mistakes.append("coverage")
    if not result["citation"]:
        mistakes.append("cited articles")
    if result["extraction"] is False:
        mistakes.append(f"repair total {row['manual_repair_total_eur'] or 'missing'}")
    if result["fraud"] == "missed":
        mistakes.append("missed fraud indicator " + "/".join(expected["fraud_indicators"]))
    if result["fraud"] == "false_alarm":
        mistakes.append("false fraud alarm")
    if result["document_issue"] == "missed":
        mistakes.append("missed total mismatch")
    if expected["ambiguity"] == "unresolvable" and result["ambiguity"] is False:
        mistakes.append("unresolved conflict without escalation and follow-up question")
    result["mistakes"] = mistakes
    return result


def ratio(hits: int, total: int) -> str:
    return f"{hits}/{total} ({hits / total:.0%})" if total else "n/a (0 cases)"


def summarise(rows: list[dict], key_claims: dict) -> list[str]:
    """Metric lines with explicit denominators (see docs/challenge_dataset.md#scoring)."""
    scored = [(row, key_claims[row["claim_id"]]["expected"], score(row, key_claims[row["claim_id"]]["expected"]))
              for row in rows]
    count = len(scored)

    def where(field, *values):
        return [result for _, _, result in scored if result[field] in values]

    times = [int(row["active_time_seconds"]) for row in rows]
    steps = sum(int(row["manual_steps"]) for row in rows)
    approve_forbidden = sum(1 for _, exp, _ in scored if "AUTO_APPROVE" not in exp["acceptable_decisions"])
    reject_forbidden = sum(1 for _, exp, _ in scored if "AUTO_REJECT" not in exp["acceptable_decisions"])
    escalate_forbidden = sum(1 for _, exp, _ in scored if "ESCALATE_ADJUSTER" not in exp["acceptable_decisions"])
    coverage = [r for r in where("coverage", "correct", "wrong", "unresolved")]
    extraction = [r for r in where("extraction", True, False)]
    fraud_positive = where("fraud", "detected", "missed")
    fraud_negative = count - len(fraud_positive)
    documents = where("document_issue", "detected", "missed")
    resolvable = [result for _, exp, result in scored if exp["ambiguity"] == "resolvable"]
    unresolvable = [result for _, exp, result in scored if exp["ambiguity"] == "unresolvable"]
    total_mistakes = sum(len(result["mistakes"]) for _, _, result in scored)
    return [
        f"Claims: {count}",
        f"Average active time: {sum(times) / count:.1f} s (min {min(times)}, max {max(times)}, total {sum(times)})",
        f"Manual steps: {steps} total, {steps / count:.1f} average",
        f"Routing accuracy: {ratio(len(where('routing', 'correct')), count)}",
        f"  unauthorized automatic payments: {len(where('routing', 'unauthorized_payment'))} "
        f"of {approve_forbidden} claims where approval is not acceptable",
        f"  wrongful rejections: {len(where('routing', 'wrongful_rejection'))} "
        f"of {reject_forbidden} claims where rejection is not acceptable",
        f"  unnecessary escalations: {len(where('routing', 'unnecessary_escalation'))} "
        f"of {escalate_forbidden} claims where escalation is not acceptable",
        f"Policy validity: {ratio(len(where('validity', True)), count)}",
        f"Coverage (claims with a determinate answer): {ratio(len(where('coverage', 'correct')), len(coverage))}, "
        f"{len(where('coverage', 'unresolved'))} left unresolved",
        f"Citations: {ratio(len(where('citation', True)), count)}",
        f"Extraction (required claims, +-{AMOUNT_TOLERANCE} EUR of the stated total): "
        f"{ratio(len(where('extraction', True)), len(extraction))}",
        f"Fraud detection: {ratio(len(where('fraud', 'detected')), len(fraud_positive))}, "
        f"false alarms {len(where('fraud', 'false_alarm'))}/{fraud_negative}",
        f"Total mismatch detection: {ratio(len(where('document_issue', 'detected')), len(documents))}",
        f"Resolvable conflicts decided correctly: {ratio(sum(1 for r in resolvable if r['ambiguity']), len(resolvable))}",
        f"Unresolvable conflicts escalated with a follow-up question: "
        f"{ratio(sum(1 for r in unresolvable if r['ambiguity']), len(unresolvable))}",
        f"Mistakes: {total_mistakes} in total",
    ]


def run_summary(write: bool) -> None:
    key_claims = {claim["claim_id"]: claim for claim in load_json(ANSWER_KEY)["claims"]}
    rows = load_rows()
    missing = [row["claim_id"] for row in rows if not is_measured(row)]
    if missing:
        sys.exit(f"Challenge baseline incomplete, not measured yet: {', '.join(missing)}")
    for row in rows:
        expected = key_claims[row["claim_id"]]["expected"]
        mistakes = score(row, expected)["mistakes"]
        row["mistakes"], row["mistake_details"] = str(len(mistakes)), "; ".join(mistakes)
        print(f"{row['claim_id']}  {row['active_time_seconds']:>5} s  {row['manual_steps']:>3} steps  "
              f"{row['manual_decision']:9} mistakes={len(mistakes)} {row['mistake_details']}")
        if expected["follow_up_question"] and row["manual_follow_up_question"].strip():
            print(f"        follow-up asked:    {row['manual_follow_up_question']}")
            print(f"        follow-up expected: {expected['follow_up_question']}")
    print()
    print("\n".join(summarise(rows, key_claims)))
    if write:
        save_rows(rows)
        print(f"Mistake columns written to {BASELINE.relative_to(ROOT)}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Advanced manual AS-IS helper (challenge claims)")
    parser.add_argument("mode", choices=["session", "summary"])
    parser.add_argument("--write", action="store_true", help="summary: store the mistake columns in the CSV")
    args = parser.parse_args()
    if args.mode == "summary":
        run_summary(args.write)
        return
    try:
        run_session()
    except (EOFError, KeyboardInterrupt):
        print("\nSession stopped. Claims finished before this point are saved; run the session again to continue.")


if __name__ == "__main__":
    main()
