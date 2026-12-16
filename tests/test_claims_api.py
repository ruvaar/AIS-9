
"""Offline tests for the Claims API."""

from datetime import date, datetime, timezone
from unittest.mock import Mock

import pytest
import psycopg

from fastapi.testclient import TestClient

from backend.db import get_connection
from backend.main import app


CLAIM_PAYLOAD = {
    "claim_id": "TEST001",
    "policy_id": "POL001",
    "incident_date": "2026-12-10",
    "incident_text": "Minor bumper damage.",
    "estimate_hash": "a" * 64,
    "total_eur": 750.0,
}


def sample_claim(**overrides):
    claim = {
        **CLAIM_PAYLOAD,
        "incident_date": date(2026, 12, 10),
        "status": "PENDING",
        "decision": None,
        "created_at": datetime(
            2026, 12, 11, tzinfo=timezone.utc
        ),
    }

    claim.update(overrides)

    return claim


@pytest.fixture
def api():
    connection = Mock()

    app.dependency_overrides[get_connection] = (
        lambda: connection
    )

    try:
        with TestClient(app) as client:
            yield client, connection
    finally:
        app.dependency_overrides.pop(
            get_connection, None
        )


# --------------------------------------------------
# POST /claims
# --------------------------------------------------

def test_create_claim(api):
    client, connection = api

    connection.execute.return_value.fetchone.side_effect = [
        {"policy_id": "POL001"},
        sample_claim(),
    ]

    response = client.post(
        "/claims",
        json=CLAIM_PAYLOAD,
    )

    assert response.status_code == 201
    assert response.json()["claim_id"] == "TEST001"
    assert response.json()["status"] == "PENDING"
    assert response.json()["decision"] is None


def test_create_claim_unknown_policy(api):
    client, connection = api

    connection.execute.return_value.fetchone.return_value = None

    response = client.post(
        "/claims",
        json=CLAIM_PAYLOAD,
    )

    assert response.status_code == 404
    assert response.json()["detail"] == "Policy not found"


def test_create_existing_claim_returns_409(api):
    client, connection = api

    connection.execute.return_value.fetchone.side_effect = [
        {"policy_id": "POL001"},
        None,
    ]

    response = client.post(
        "/claims",
        json=CLAIM_PAYLOAD,
    )

    assert response.status_code == 409


@pytest.mark.parametrize(
    "field,value",
    [
        ("claim_id", ""),
        ("policy_id", ""),
        ("incident_text", ""),
        ("incident_date", "invalid-date"),
        ("estimate_hash", "invalid-hash"),
        ("total_eur", -100),
    ],
)
def test_create_claim_invalid_input(api, field, value):
    client, connection = api

    payload = {
        **CLAIM_PAYLOAD,
        field: value,
    }

    response = client.post(
        "/claims",
        json=payload,
    )

    assert response.status_code == 422

    connection.execute.assert_not_called()


# --------------------------------------------------
# GET /claims/{claim_id}
# --------------------------------------------------

def test_get_existing_claim(api):
    client, connection = api

    connection.execute.return_value.fetchone.return_value = (
        sample_claim()
    )

    response = client.get("/claims/TEST001")

    assert response.status_code == 200
    assert response.json()["claim_id"] == "TEST001"
    assert response.json()["total_eur"] == 750.0


def test_get_unknown_claim(api):
    client, connection = api

    connection.execute.return_value.fetchone.return_value = None

    response = client.get("/claims/UNKNOWN")

    assert response.status_code == 404


# --------------------------------------------------
# GET /claims/history/{policy_id}
# --------------------------------------------------

def test_get_claim_history(api):
    client, connection = api

    connection.execute.return_value.fetchone.side_effect = [
        {"policy_id": "POL001"},
        {
            "count_last_6_months": 3,
            "count_last_12_months": 3,
        },
    ]

    connection.execute.return_value.fetchall.return_value = [
        sample_claim(claim_id="H001"),
        sample_claim(claim_id="H002"),
        sample_claim(claim_id="H003"),
    ]

    response = client.get(
        "/claims/history/POL001"
    )

    assert response.status_code == 200

    data = response.json()

    assert data["policy_id"] == "POL001"
    assert len(data["claims"]) == 3
    assert data["count_last_6_months"] == 3
    assert data["count_last_12_months"] == 3


def test_empty_claim_history(api):
    client, connection = api

    connection.execute.return_value.fetchone.side_effect = [
        {"policy_id": "POL001"},
        {
            "count_last_6_months": 0,
            "count_last_12_months": 0,
        },
    ]

    connection.execute.return_value.fetchall.return_value = []

    response = client.get(
        "/claims/history/POL001"
    )

    assert response.status_code == 200
    assert response.json()["claims"] == []
    assert response.json()["count_last_6_months"] == 0


def test_history_unknown_policy(api):
    client, connection = api

    connection.execute.return_value.fetchone.return_value = None

    response = client.get(
        "/claims/history/UNKNOWN"
    )

    assert response.status_code == 404


@pytest.mark.parametrize("incident_date", [None, "2026-12-10"])
def test_history_excludes_current_claim(api, incident_date):
    client, connection = api

    connection.execute.return_value.fetchone.side_effect = [
        {"policy_id": "POL001"},
        {
            "count_last_6_months": 0,
            "count_last_12_months": 0,
        },
    ]

    connection.execute.return_value.fetchall.return_value = []

    params = {"exclude_claim_id": "TEST001"}
    if incident_date:
        params["incident_date"] = incident_date
    response = client.get("/claims/history/POL001", params=params)

    assert response.status_code == 200

    calls = connection.execute.call_args_list
    reference = date.fromisoformat(incident_date) if incident_date else None
    assert calls[1].args[1] == ("POL001", "TEST001", reference, reference)
    assert calls[2].args[1] == (reference, "POL001", "TEST001")


# --------------------------------------------------
# GET /claims/duplicate-check
# --------------------------------------------------

def test_duplicate_estimate_detected(api):
    client, connection = api

    connection.execute.return_value.fetchall.return_value = [
        {"claim_id": "H005"},
    ]

    response = client.get(
        "/claims/duplicate-check",
        params={
            "estimate_hash": "e" * 64,
            "exclude_claim_id": "TEST001",
        },
    )

    assert response.status_code == 200

    assert response.json() == {
        "is_duplicate": True,
        "matching_claim_ids": ["H005"],
    }


def test_unique_estimate(api):
    client, connection = api

    connection.execute.return_value.fetchall.return_value = []

    response = client.get(
        "/claims/duplicate-check",
        params={
            "estimate_hash": "9" * 64,
            "exclude_claim_id": "TEST001",
        },
    )

    assert response.status_code == 200

    assert response.json() == {
        "is_duplicate": False,
        "matching_claim_ids": [],
    }


def test_duplicate_check_excludes_current_claim(api):
    client, connection = api

    connection.execute.return_value.fetchall.return_value = []

    response = client.get(
        "/claims/duplicate-check",
        params={
            "estimate_hash": "A" * 64,
            "exclude_claim_id": "TEST001",
        },
    )

    assert response.status_code == 200

    query, parameters = (
        connection.execute.call_args.args
    )

    assert "claim_id != %s" in query
    assert parameters == ("a" * 64, "TEST001")


def test_duplicate_check_invalid_hash(api):
    client, connection = api

    response = client.get(
        "/claims/duplicate-check",
        params={
            "estimate_hash": "invalid",
            "exclude_claim_id": "TEST001",
        },
    )

    assert response.status_code == 422

    connection.execute.assert_not_called()


# --------------------------------------------------
# PATCH /claims/{claim_id}/decision
# --------------------------------------------------

def test_update_claim_decision(api):
    client, connection = api

    connection.execute.return_value.fetchone.return_value = (
        sample_claim(
            status="CLOSED",
            decision="AUTO_APPROVE",
        )
    )

    response = client.patch(
        "/claims/TEST001/decision",
        json={
            "status": "CLOSED",
            "decision": "AUTO_APPROVE",
        },
    )

    assert response.status_code == 200
    assert response.json()["status"] == "CLOSED"

    assert response.json()["decision"] == (
        "AUTO_APPROVE"
    )


def test_update_unknown_claim(api):
    client, connection = api

    connection.execute.return_value.fetchone.return_value = None

    response = client.patch(
        "/claims/UNKNOWN/decision",
        json={
            "status": "CLOSED",
            "decision": "AUTO_REJECT",
        },
    )

    assert response.status_code == 404


# --------------------------------------------------
# Database failure
# --------------------------------------------------

def test_database_failure_returns_503(api):
    client, connection = api

    connection.execute.side_effect = (
        psycopg.OperationalError(
            "Private database connection details"
        )
    )

    response = client.get("/claims/TEST001")

    assert response.status_code == 503

    assert response.json() == {
        "detail": "Database unavailable",
    }


# --------------------------------------------------
# SQL injection protection
# --------------------------------------------------

def test_claim_identifier_is_parameterized(api):
    client, connection = api

    connection.execute.return_value.fetchone.return_value = None

    malicious_id = "TEST001' OR 1=1--"

    response = client.get(
        "/claims/TEST001%27%20OR%201=1--"
    )

    assert response.status_code == 404

    query, parameters = (
        connection.execute.call_args.args
    )

    assert "WHERE claim_id = %s" in query
    assert "OR 1=1" not in query
    assert parameters == (malicious_id,)
