import io
import json
import os
from pathlib import Path
from time import monotonic, sleep
from uuid import uuid4

import httpx
import psycopg
from dotenv import load_dotenv
from psycopg.rows import dict_row
from pypdf import PdfWriter
from pypdf.errors import PyPdfError


ROOT = Path(__file__).resolve().parents[1]
TRACE_PATH = ROOT / "logs/agent_runs.jsonl"
AGENTS = {"intake", "assessment", "risk"}
REVIEW_TASK = "Activity_16h305e"


def payout_rows(db, claim_id):
    rows = db.execute(
        "SELECT p.payout_id, p.amount_eur, p.idempotency_key FROM claims.claims c "
        "LEFT JOIN payment.payouts p USING (claim_id) WHERE c.claim_id = %s", (claim_id,),
    ).fetchall()
    if not rows:
        raise RuntimeError("Claim is missing from PostgreSQL. Check DATABASE_URL against BACKEND_URL.")
    return [row for row in rows if row["payout_id"] is not None]


def wait_for_outcome(http, task_search, claim_id, process_key, expected, timeout=120):
    deadline = monotonic() + timeout
    while monotonic() < deadline:
        claim = http.get(f"/claims/{claim_id}").raise_for_status().json()
        status, decision = claim["status"], claim["decision"]
        if expected is not None and decision == expected and status == "CLOSED":
            return claim
        if status == "CLOSED" or (decision is not None and decision != expected):
            raise RuntimeError(f"Unexpected outcome: {status} / {decision}")
        if expected is None and status == "PENDING":
            tasks = http.post(task_search, json={"filter": {
                "processInstanceKey": str(process_key), "elementId": REVIEW_TASK, "state": "CREATED",
            }}).raise_for_status().json()
            if tasks["items"]:
                return claim
        sleep(2)
    raise RuntimeError(f"Timed out after {timeout} seconds waiting for {expected or 'adjuster review'}")


def verify_case(http, db, task_search, scenario, claim_id, fixture):
    fields = {"claim_id": claim_id, "policy_id": fixture["policy_id"],
              "incident_date": fixture["incident_date"], "incident_text": fixture["incident_description"]}
    if scenario == "REJ":
        fields["policy_id"] = "POL006"
    if scenario == "ESC":
        pdf = f"%PDF-1.7\nTruncated estimate for {claim_id}\n".encode("ascii")
    else:
        buffer = io.BytesIO()
        writer = PdfWriter(clone_from=ROOT / fixture["repair_estimate_pdf"])
        writer.add_metadata({"/Subject": claim_id})
        writer.write(buffer)
        pdf = buffer.getvalue()
    result = http.post("/claims/submit", data=fields,
                       files={"file": (f"{claim_id}.pdf", pdf, "application/pdf")}).raise_for_status().json()
    key = str(result["process_instance_key"])
    if result["claim_id"] != claim_id or not key.isdecimal() or int(key) <= 0:
        raise RuntimeError("Submission did not return a valid process instance key for this claim")
    print(f"  {claim_id}  process {key}", flush=True)
    expected = {"STP": "AUTO_APPROVE", "REJ": "AUTO_REJECT", "ESC": None}[scenario]
    claim = wait_for_outcome(http, task_search, claim_id, key, expected)
    payouts = payout_rows(db, claim_id)
    if scenario != "STP":
        if payouts:
            raise RuntimeError("Unexpected payout")
        return "No payout; approve or reject in Tasklist" if scenario == "ESC" else "No payout"

    idempotency_key = f"payout-{claim_id}"
    if (len(payouts) != 1 or payouts[0]["idempotency_key"] != idempotency_key
            or float(payouts[0]["amount_eur"]) != claim["total_eur"]):
        raise RuntimeError("Expected one existing payout for the approved total")
    replay = http.post("/payments/execute", json={"claim_id": claim_id, "amount_eur": claim["total_eur"],
                                                  "idempotency_key": idempotency_key}).raise_for_status()
    if (replay.status_code != 200 or replay.json()["payout_id"] != payouts[0]["payout_id"]
            or payout_rows(db, claim_id) != payouts):
        raise RuntimeError("Payout replay did not return the existing record")
    return "One payout; replay returned the same record"


def verify_traces(claim_ids):
    seen = {claim_id: set() for claim_id in claim_ids}
    for line in TRACE_PATH.read_text(encoding="utf-8").splitlines():
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            continue  # Another worker may be appending the last line.
        if record["claim_id"] in seen:
            seen[record["claim_id"]].add(record["agent"])
    missing = [f"{claim_id}: {', '.join(sorted(AGENTS - agents))}" for claim_id, agents in seen.items() if AGENTS - agents]
    if missing:
        raise RuntimeError("Missing agent traces for " + "; ".join(missing))
    return "Intake, Assessment and Risk entries found for both evaluated claims"


def main():
    load_dotenv(ROOT / ".env")
    backend_url = os.getenv("BACKEND_URL", "http://127.0.0.1:8001")
    mcp_url = os.getenv("MCP_URL") or os.getenv("MCP_SERVER_URL", "http://127.0.0.1:8000/mcp")
    task_search = os.getenv("CAMUNDA_URL", "http://127.0.0.1:8080").rstrip("/") + "/v2/user-tasks/search"
    run_id = uuid4().hex[:12]
    claim_ids = {case: f"E2E-{case}-{run_id}" for case in ("STP", "REJ", "ESC")}
    checks = []
    errors = (httpx.HTTPError, psycopg.Error, PyPdfError, OSError, RuntimeError, ValueError, KeyError)
    try:
        with httpx.Client(base_url=backend_url, timeout=15) as http, psycopg.connect(
            os.getenv("DATABASE_URL", ""), connect_timeout=3, autocommit=True, row_factory=dict_row,
            options="-c default_transaction_read_only=on",
        ) as db:
            http.get("/health").raise_for_status()
            mcp = http.post(mcp_url, headers={"Accept": "application/json, text/event-stream"},
                            json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"}).raise_for_status().json()
            if not mcp.get("result", {}).get("tools"):
                raise RuntimeError("MCP did not return a tool list")
            http.post(task_search, json={"page": {"limit": 1}}).raise_for_status()
            db.execute("SELECT 1 FROM payment.payouts LIMIT 0")
            cases = json.loads((ROOT / "data/eval_dataset_30.json").read_text(encoding="utf-8"))["claims"]
            fixture = next((case for case in cases if case["claim_id"] == "C001"), None)
            if fixture is None:
                raise RuntimeError("Clean fixture is unavailable")
            checks.append(("Preflight", True, "Backend, MCP, Camunda and PostgreSQL are reachable"))
            for scenario, claim_id in claim_ids.items():
                try:
                    checks.append((scenario, True, verify_case(http, db, task_search, scenario, claim_id, fixture)))
                except errors as exc:
                    checks.append((scenario, False, str(exc)))
            try:
                checks.append(("Traces", True, verify_traces([claim_ids["STP"], claim_ids["ESC"]])))
            except errors as exc:
                checks.append(("Traces", False, str(exc)))
    except psycopg.Error:
        checks.append(("Preflight", False, "PostgreSQL check failed. Set DATABASE_URL for this backend."))
    except errors as exc:
        checks.append(("Preflight", False, str(exc)))

    print(f"\n{'Check':<12} {'Result':<7} Details")
    for name, passed, details in checks:
        print(f"{name:<12} {'PASS' if passed else 'FAIL':<7} {details}")
    return 0 if all(passed for _, passed, _ in checks) else 1


if __name__ == "__main__":
    raise SystemExit(main())
