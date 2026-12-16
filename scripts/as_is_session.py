"""Helper for the manual AS-IS baseline (10 claims, see docs/as_is_baseline.md).

    python -s scripts/as_is_session.py session   # run or continue the timed manual session
    python -s scripts/as_is_session.py summary   # after all 10 rows: compare with ground truth

The session mode only shows what a claims clerk would receive (claim data,
policy table, claim history, file paths). It never shows expected results and
makes no decisions; it only measures time and stores what you enter.
"""

import argparse
import csv
import json
import re
import sys
import time
from datetime import date
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATASET = ROOT / "data" / "eval_dataset_30.json"
BASELINE = ROOT / "data" / "as_is_baseline.csv"
SEED_SQL = ROOT / "db" / "init" / "02_seed_policies.sql"
TERMS_PDF = ROOT / "data" / "insurance_terms.pdf"

MEASURED = ["active_time_seconds", "manual_steps", "manual_decision"]
MANUAL_TO_PROCESS = {"APPROVE": "AUTO_APPROVE", "REJECT": "AUTO_REJECT", "ESCALATE": "ESCALATE_ADJUSTER"}
AMOUNT_TOLERANCE = Decimal("1.00")  # same +-1 EUR tolerance as the automated extraction metric


def load_rows() -> tuple[list[str], list[dict]]:
    with open(BASELINE, newline="", encoding="utf-8") as file:
        reader = csv.DictReader(file)
        return list(reader.fieldnames), list(reader)


def save_rows(columns: list[str], rows: list[dict]) -> None:
    with open(BASELINE, "w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=columns, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def is_measured(row: dict) -> bool:
    return all(row[column].strip() for column in MEASURED)


def ask(prompt: str, allowed: set[str] | None = None, kind: str = "text") -> str:
    """Ask until the answer is valid. kind is "text", "count" (whole number >= 1) or "amount"."""
    while True:
        value = input(f"  {prompt}: ").strip()
        if allowed is not None and value.upper() not in allowed:
            print(f"    Please enter one of: {', '.join(sorted(allowed))}")
        elif kind == "count" and not (value.isdigit() and int(value) >= 1):
            print("    Please enter a whole number of at least 1.")
        elif kind == "amount" and value and not re.fullmatch(r"\d+(\.\d{1,2})?", value):
            print("    Please enter an amount such as 1234.56, or leave it empty.")
        else:
            return value.upper() if allowed is not None else value


def print_reference_material(data: dict) -> None:
    print("\nREFERENCE MATERIAL (available during every case)")
    print(f"  Policy terms (12 articles): {TERMS_PDF.relative_to(ROOT)}")
    print("  Policy table:")
    rows = re.findall(r"\('(POL\d+)', '(\w+)', '([\d-]+)', '([\d-]+)', ([\d.]+)\)",
                      SEED_SQL.read_text(encoding="utf-8"))
    print(f"    {'policy':8} {'type':9} {'valid_from':11} {'valid_to':11} deductible_eur")
    for policy_id, kind, start, end, deductible in rows:
        print(f"    {policy_id:8} {kind:9} {start:11} {end:11} {deductible}")
    print("  Claim history (all earlier claims, any policy):")
    for record in data["historical_claims"]:
        print(f"    {record['claim_id']}  {record['policy_id']}  incident {record['incident_date']}  "
              f"total {record['total_eur']} EUR  estimate ref {record['estimate_reference']}  "
              f"file {record['estimate_pdf']}")
        print(f"          {record['incident_text']}")


def run_session() -> None:
    data = json.loads(DATASET.read_text(encoding="utf-8"))
    claims = {claim["claim_id"]: claim for claim in data["claims"]}
    columns, rows = load_rows()
    pending = sorted((row for row in rows if not is_measured(row)), key=lambda row: int(row["session_order"]))
    if not pending:
        print("All 10 baseline claims are already recorded. Run the summary mode.")
        return
    evaluator = input("Evaluator name or initials: ").strip()
    print_reference_material(data)
    print(f"\n{len(pending)} claims left. Timing covers only your active work on one claim.")

    for row in pending:
        claim = claims[row["claim_id"]]
        input(f"\nCase {row['session_order']} of 10 - press Enter to show the claim and START the timer...")
        started = time.perf_counter()
        print(f"\n  Claim:        {claim['claim_id']}")
        print(f"  Policy ID:    {claim['policy_id']}")
        print(f"  Incident on:  {claim['incident_date']}")
        print(f"  Description:  {claim['incident_description']}")
        print(f"  Estimate PDF: {claim['repair_estimate_pdf']}")
        input("\n  Work on the claim. When your decision is written down, press Enter to STOP the timer...")
        seconds = round(time.perf_counter() - started)
        print(f"  Active time: {seconds} s (data entry below is not timed)")

        row.update({
            "evaluator": evaluator,
            "session_date": date.today().isoformat(),
            "active_time_seconds": str(seconds),
            "manual_steps": ask("Number of manual steps (see the step definition)", kind="count"),
            "manual_policy_valid": ask("Policy valid on the incident date? Y/N", {"Y", "N"}),
            "manual_covered": ask("Covered? Y/N/UNCLEAR/NOT_CHECKED", {"Y", "N", "UNCLEAR", "NOT_CHECKED"}),
            "manual_articles": ask("Articles you relied on, separated by ';' (e.g. 3;12)"),
            "manual_repair_total_eur": ask("Stated estimate total in EUR (empty if unavailable)", kind="amount"),
            "manual_fraud_indicators": ask("Fraud or document problems noticed (empty if none)"),
            "manual_decision": ask("Decision APPROVE/REJECT/ESCALATE", set(MANUAL_TO_PROCESS)),
            "notes": ask("Notes (interruptions, difficulties; optional)"),
        })
        save_rows(columns, rows)
        print("  Saved.")
    print("\nSession complete. Run: python -s scripts/as_is_session.py summary")


def matches_stated_total(entered: str, stated: float | None) -> bool:
    if stated is None:
        return not entered.strip()
    return bool(entered.strip()) and abs(Decimal(entered) - Decimal(str(stated))) <= AMOUNT_TOLERANCE


def find_mistakes(row: dict, claim: dict) -> list[str]:
    """Compare one recorded manual result with the ground truth."""
    expected, mistakes = claim["expected"], []
    if MANUAL_TO_PROCESS[row["manual_decision"]] not in expected["acceptable_decisions"]:
        mistakes.append(f"decision {row['manual_decision']} (expected {expected['decision']})")
    if (row["manual_policy_valid"] == "Y") is not expected["policy_active"]:
        mistakes.append("policy validity")
    if expected["policy_active"] and expected["covered"] is not None and row["manual_covered"] in ("Y", "N"):
        if (row["manual_covered"] == "Y") is not expected["covered"]:
            mistakes.append("coverage")
    stated = claim["estimate"]["stated_total_eur"]
    entered = row["manual_repair_total_eur"]
    if not matches_stated_total(entered, stated):
        mistakes.append(f"repair total {entered or 'missing'}")
    cited_articles = {article.strip() for article in row["manual_articles"].split(";") if article.strip()}
    if cited_articles.difference(map(str, expected["decision_articles"])):
        mistakes.append("cited article")
    noticed = bool(row["manual_fraud_indicators"].strip())
    if expected["fraud_indicators"] and not noticed:
        mistakes.append("missed fraud indicator " + "/".join(expected["fraud_indicators"]))
    return mistakes


def run_summary(write: bool) -> None:
    data = json.loads(DATASET.read_text(encoding="utf-8"))
    claims = {claim["claim_id"]: claim for claim in data["claims"]}
    columns, rows = load_rows()
    missing = [row["claim_id"] for row in rows if not is_measured(row)]
    if missing:
        sys.exit(f"Baseline incomplete, not measured yet: {', '.join(missing)}")

    total_mistakes = correct_totals = 0
    for row in rows:
        claim = claims[row["claim_id"]]
        mistakes = find_mistakes(row, claim)
        total_mistakes += len(mistakes)
        correct_totals += matches_stated_total(row["manual_repair_total_eur"], claim["estimate"]["stated_total_eur"])
        row["mistakes"], row["mistake_details"] = str(len(mistakes)), "; ".join(mistakes)
        print(f"{row['claim_id']}  {row['category']:21} {row['active_time_seconds']:>5} s  "
              f"{row['manual_steps']:>3} steps  {row['manual_decision']:9} mistakes={len(mistakes)} "
              f"{row['mistake_details']}")
    count = len(rows)
    times = [int(row["active_time_seconds"]) for row in rows]
    total_steps = sum(int(row["manual_steps"]) for row in rows)
    wrong_routes = sum(1 for row in rows if row["mistake_details"].startswith("decision"))
    correct_routes = count - wrong_routes
    print(f"\nClaims: {count}")
    print(f"Average active time: {sum(times) / count:.1f} s (min {min(times)}, max {max(times)}, total {sum(times)})")
    print(f"Manual steps: {total_steps} total, {total_steps / count:.1f} average")
    print(f"Decision accuracy: {correct_routes}/{count} ({correct_routes / count:.1%})")
    print(f"Extraction accuracy: {correct_totals}/{count} ({correct_totals / count:.1%})")
    print(f"Mistakes: {total_mistakes} in total, {wrong_routes} wrong decisions")
    if write:
        save_rows(columns, rows)
        print(f"Mistake columns written to {BASELINE.relative_to(ROOT)}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Manual AS-IS baseline helper")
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
