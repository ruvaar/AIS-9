"""Read-only live smoke check for the seeded milestone stack (Python stdlib only).

Run from anywhere: python scripts/verify_api.py [http://127.0.0.1:8001]
Requires the unmodified synthetic policy seed. No LLM or external API calls.
"""

import json
import sys
from datetime import date
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

BASE = (sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8001").rstrip("/")
ROOT = Path(__file__).resolve().parents[1]
checks = 0


def request(path, expected_status=200, payload=None, raw=False):
    global checks
    data = None if payload is None else json.dumps(payload).encode()
    req = Request(BASE + path, data=data, headers={"Content-Type": "application/json"})
    try:
        response = urlopen(req, timeout=10)
    except HTTPError as error:
        response = error
    with response:
        content = response.read().decode()
        assert response.code == expected_status, (path, response.code, content)
    checks += 1
    return content if raw else json.loads(content)


def validate(policy_id, incident_date, exists, active, reason):
    result = request(f"/policies/{policy_id}/validate", payload={"incident_date": incident_date})
    assert result == {
        "policy_id": policy_id, "incident_date": incident_date,
        "exists": exists, "policy_active": active, "reason": reason,
    }, result


def current_status(start, end):
    return "not_yet_active" if date.today() < start else "expired" if date.today() > end else "active"


assert request("/health") == {"status": "ok", "database": "connected"}
assert request("/policies/POL001") == {
    "policy_id": "POL001", "status": current_status(date(2026, 1, 1), date(2026, 12, 31)),
    "coverage_type": "CASCO", "valid_from": "2026-01-01", "valid_to": "2026-12-31",
    "deductible_eur": 250.0,
}
assert request("/policies/POL006")["status"] == current_status(date(2025, 1, 1), date(2025, 12, 31))
assert request("/policies/UNKNOWN", 404) == {"detail": "Policy not found"}
claims = json.loads((ROOT / "data/sample_claims.json").read_text(encoding="utf-8"))
for claim in claims:
    active = claim["expected"]["policy_active"]
    validate(claim["policy_id"], claim["incident_date"], True, active, "valid" if active else "expired")
for incident, active, reason in [
    ("2026-01-01", True, "valid"), ("2026-12-31", True, "valid"),
    ("2025-12-31", False, "not_yet_valid"), ("2027-01-01", False, "expired"),
]:
    validate("POL001", incident, True, active, reason)
validate("POL006", "2025-06-15", True, True, "valid")
validate("UNKNOWN", "2026-11-20", False, False, "policy_not_found")
for payload in [{}, {"incident_date": "invalid"}, {"incident_date": "2026-02-30"}]:
    result = request("/policies/POL001/validate", 422, payload)
    assert result["detail"][0]["loc"] == ["body", "incident_date"]
assert request("/policies/POL001%27%20OR%201=1--", 404) == {"detail": "Policy not found"}
assert "swagger-ui" in request("/docs", raw=True)
schema = request("/openapi.json")
assert {"/health", "/policies/{policy_id}", "/policies/{policy_id}/validate"}.issubset(schema["paths"])
assert "Policy" in schema["components"]["schemas"]
assert "ValidationResult" in schema["components"]["schemas"]
print(f"PASS: {checks} live HTTP checks; {len(claims)} sample claims match policy_active ground truth.")
