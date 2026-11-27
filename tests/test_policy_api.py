"""Focused policy API contract tests, independent of Docker and external APIs."""

from datetime import date
from unittest.mock import Mock

import psycopg
import pytest
from fastapi.testclient import TestClient

from backend.db import get_connection
from backend.main import app


@pytest.fixture
def api():
    connection = Mock()
    connection.execute.return_value.fetchone.return_value = {
        "policy_id": "POL001",
        "coverage_type": "CASCO",
        "valid_from": date(2026, 1, 1),
        "valid_to": date(2026, 12, 31),
        "deductible_eur": 250,
    }
    app.dependency_overrides[get_connection] = lambda: connection
    with TestClient(app) as client:
        yield client, connection
    app.dependency_overrides.clear()


def test_get_policy_matches_mcp_contract(api, monkeypatch):
    import backend.policy.router as policy_router

    class MilestoneDate(date):
        @classmethod
        def today(cls):
            return cls(2026, 11, 27)

    monkeypatch.setattr(policy_router, "date", MilestoneDate)
    client, _ = api
    response = client.get("/policies/POL001")
    assert response.status_code == 200
    assert response.json() == {
        "policy_id": "POL001", "status": "active", "coverage_type": "CASCO",
        "valid_from": "2026-01-01", "valid_to": "2026-12-31",
        "deductible_eur": 250.0,
    }


@pytest.mark.parametrize(
    "incident_date,active,reason",
    [
        ("2026-11-20", True, "valid"),
        ("2026-01-01", True, "valid"),
        ("2026-12-31", True, "valid"),
        ("2025-12-31", False, "not_yet_valid"),
        ("2027-01-01", False, "expired"),
    ],
    ids=["sample-active", "start-inclusive", "end-inclusive", "before-start", "after-end"],
)
def test_validation_uses_inclusive_incident_dates(api, incident_date, active, reason):
    client, _ = api
    response = client.post("/policies/POL001/validate", json={"incident_date": incident_date})
    assert response.status_code == 200
    assert response.json() == {
        "policy_id": "POL001", "incident_date": incident_date, "exists": True,
        "policy_active": active, "reason": reason,
    }


@pytest.mark.parametrize(
    "incident_date,active,reason",
    [("2026-11-20", False, "expired"), ("2025-06-15", True, "valid")],
    ids=["sample-expired", "historical-active"],
)
def test_expired_policy_is_checked_at_incident_date(api, incident_date, active, reason):
    client, connection = api
    connection.execute.return_value.fetchone.return_value.update(
        policy_id="POL006", valid_from=date(2025, 1, 1), valid_to=date(2025, 12, 31)
    )
    response = client.post("/policies/POL006/validate", json={"incident_date": incident_date})
    assert response.status_code == 200
    assert response.json() == {
        "policy_id": "POL006", "incident_date": incident_date, "exists": True,
        "policy_active": active, "reason": reason,
    }


def test_nonexistent_policy_returns_lookup_404_and_negative_validation(api):
    client, connection = api
    connection.execute.return_value.fetchone.return_value = None
    response = client.get("/policies/UNKNOWN")
    assert response.status_code == 404
    assert response.json() == {"detail": "Policy not found"}
    response = client.post("/policies/UNKNOWN/validate", json={"incident_date": "2026-11-20"})
    assert response.status_code == 200
    assert response.json() == {
        "policy_id": "UNKNOWN", "incident_date": "2026-11-20", "exists": False,
        "policy_active": False, "reason": "policy_not_found",
    }


@pytest.mark.parametrize(
    "payload", [{}, {"incident_date": "invalid"}, {"incident_date": "2026-02-30"}],
    ids=["missing-date", "malformed-date", "impossible-date"],
)
def test_invalid_incident_date_returns_422(api, payload):
    client, _ = api
    response = client.post("/policies/POL001/validate", json=payload)
    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == ["body", "incident_date"]


@pytest.mark.parametrize(
    "method,path,payload",
    [("GET", "/health", None), ("GET", "/policies/POL001", None),
     ("POST", "/policies/POL001/validate", {"incident_date": "2026-11-20"})],
    ids=["health", "lookup", "validation"],
)
def test_database_failure_returns_503_without_details(api, method, path, payload):
    client, connection = api
    connection.execute.side_effect = psycopg.OperationalError("private connection details")
    response = client.request(method, path, json=payload)
    assert response.status_code == 503
    assert response.json() == {"detail": "Database unavailable"}


def test_policy_identifier_is_a_query_parameter(api):
    client, connection = api
    connection.execute.return_value.fetchone.return_value = None
    response = client.get("/policies/POL001%27%20OR%201=1--")
    assert response.status_code == 404
    query, parameters = connection.execute.call_args.args
    assert parameters == ("POL001' OR 1=1--",)
    assert "WHERE policy_id = %s" in query
    assert "OR 1=1" not in query
