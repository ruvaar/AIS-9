import asyncio
import json
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
import xml.etree.ElementTree as ET

import pytest
from pyzeebe import ZeebeTaskRouter

from agents.intake_agent import agent
from agents.intake_agent.schemas import IntakeDecision
from scripts.submit_claim import PROCESS_ID
from workers import assessment_worker, intake_worker, notification_worker, payout_worker, policy_worker, risk_worker


ROOT = Path(__file__).resolve().parents[1]
DMN = {"d": "https://www.omg.org/spec/DMN/20191111/MODEL/"}
BPMN = {"b": "http://www.omg.org/spec/BPMN/20100524/MODEL", "z": "http://camunda.org/schema/zeebe/1.0"}


@pytest.fixture(scope="module")
def workflow():
    return ET.parse(ROOT / "camunda/to-be.bpmn")


def service_task_types(workflow):
    return {
        task.attrib["id"]: task.find("b:extensionElements/z:taskDefinition", BPMN).attrib["type"]
        for task in workflow.findall(".//b:serviceTask", BPMN)
    }


def decision_table():
    return ET.parse(ROOT / "camunda/claim-decision.dmn").find(".//d:decisionTable", DMN)


def entries(rule):
    return [entry.findtext("d:text", default="", namespaces=DMN).strip()
            for entry in rule.findall("d:inputEntry", DMN)]


def test_review_rule_has_priority_and_ignores_other_inputs():
    table = decision_table()
    assert table.attrib["hitPolicy"] == "FIRST"
    inputs = table.findall("d:input", DMN)
    expressions = [item.findtext("d:inputExpression/d:text", namespaces=DMN) for item in inputs]
    review = expressions.index("needs_human_review")
    assert inputs[review].find("d:inputExpression", DMN).attrib["typeRef"] == "boolean"
    first = table.findall("d:rule", DMN)[0]
    assert entries(first)[review] == "true"
    assert all(value == "-" for index, value in enumerate(entries(first)) if index != review)
    assert first.findtext("d:outputEntry/d:text", namespaces=DMN) == '"ESCALATE_ADJUSTER"'


def test_automatic_rules_require_explicit_false_and_fallback_is_review():
    table = decision_table()
    expressions = [item.findtext("d:inputExpression/d:text", namespaces=DMN)
                   for item in table.findall("d:input", DMN)]
    review = expressions.index("needs_human_review")
    rules = table.findall("d:rule", DMN)
    automatic = []
    for rule in rules:
        assert len(entries(rule)) == len(expressions)
        output = rule.findtext("d:outputEntry/d:text", namespaces=DMN)
        if output in ('"AUTO_APPROVE"', '"AUTO_REJECT"'):
            automatic.append(output)
            assert entries(rule)[review] == "false"
        if output == '"AUTO_APPROVE"':
            assert entries(rule)[expressions.index("total_eur")] == "(0..2000]"
    assert set(automatic) == {'"AUTO_APPROVE"', '"AUTO_REJECT"'}
    assert all(value == "-" for value in entries(rules[-1]))
    assert rules[-1].findtext("d:outputEntry/d:text", namespaces=DMN) == '"ESCALATE_ADJUSTER"'


def test_six_bpmn_job_types_match_registered_workers(workflow):
    router = ZeebeTaskRouter()
    for module in (policy_worker, intake_worker, assessment_worker, risk_worker, payout_worker, notification_worker):
        module.register(router)
    assert sorted(service_task_types(workflow).values()) == sorted(task.type for task in router.tasks)
    assert len(router.tasks) == 6


def test_uploaded_claims_proceed_directly_to_policy_validation(workflow):
    process = workflow.find("b:process", BPMN)
    assert process.attrib["id"] == PROCESS_ID
    flows = {flow.attrib["id"]: flow for flow in process.findall("b:sequenceFlow", BPMN)}
    start = process.find("b:startEvent", BPMN)
    initial = flows[start.findtext("b:outgoing", namespaces=BPMN)]
    gateway = process.find(f"b:exclusiveGateway[@id='{initial.attrib['targetRef']}']", BPMN)
    manual = flows[gateway.attrib["default"]]
    assert process.find(f"b:userTask[@id='{manual.attrib['targetRef']}']", BPMN) is not None
    submitted = flows["Flow_UseSubmittedClaim"]
    assert submitted.attrib["sourceRef"] == gateway.attrib["id"]
    assert submitted.findtext("b:conditionExpression", namespaces=BPMN) == (
        "=claim_id != null and document_id != null and estimate_hash != null"
    )
    assert service_task_types(workflow)[submitted.attrib["targetRef"]] == "verify-policy"


def test_parallel_results_are_aggregated_in_the_dmn_input_mapping(workflow):
    task = workflow.find(".//b:businessRuleTask", BPMN)
    decision = task.find("b:extensionElements/z:calledDecision", BPMN)
    assert decision.attrib == {"decisionId": "claim-decision", "resultVariable": "decision"}
    mapping = task.find("b:extensionElements/z:ioMapping/z:input[@target='needs_human_review']", BPMN)
    assert mapping.attrib["source"] == (
        "=intake_needs_review = true or assessment_needs_review = true or risk_needs_review = true "
        "or validation_passed = false or total_eur = null or total_eur <= 0"
    )

    flows = workflow.findall(".//b:sequenceFlow", BPMN)
    join_id = next(flow.attrib["sourceRef"] for flow in flows if flow.attrib["targetRef"] == task.attrib["id"])
    assert workflow.find(f".//b:parallelGateway[@id='{join_id}']", BPMN) is not None
    jobs = service_task_types(workflow)
    assert {jobs[flow.attrib["sourceRef"]] for flow in flows if flow.attrib["targetRef"] == join_id} == {
        "intake-agent", "assessment-agent", "risk-agent",
    }


def test_early_policy_rejection_sets_the_decision_before_notification(workflow):
    jobs = service_task_types(workflow)
    policy_id = next(task_id for task_id, job in jobs.items() if job == "verify-policy")
    task = workflow.find(f".//b:serviceTask[@id='{policy_id}']", BPMN)
    outputs = task.findall("b:extensionElements/z:ioMapping/z:output", BPMN)
    assert {output.attrib["target"]: output.attrib["source"] for output in outputs} == {
        "policy_active": "=policy_active",
        "policy_reason": "=policy_reason",
        "policy_exists": "=policy_exists",
        "decision": '=if policy_active = false then "AUTO_REJECT" else null',
    }
    flows = workflow.findall(".//b:sequenceFlow", BPMN)
    gateway = next(flow.attrib["targetRef"] for flow in flows if flow.attrib["sourceRef"] == policy_id)
    reject = next(flow for flow in flows if flow.attrib["sourceRef"] == gateway
                  and flow.findtext("b:conditionExpression", namespaces=BPMN) == "=policy_active = false")
    assert jobs[reject.attrib["targetRef"]] == "send-notification"


def test_escalation_routes_to_review_and_hands_off_the_manual_decision(workflow):
    flows = workflow.findall(".//b:sequenceFlow", BPMN)
    escalate = next(flow for flow in flows
                    if flow.findtext("b:conditionExpression", namespaces=BPMN) == '=decision = "ESCALATE_ADJUSTER"')
    task = workflow.find(f".//b:userTask[@id='{escalate.attrib['targetRef']}']", BPMN)
    assert task.find("b:extensionElements/z:formDefinition", BPMN).attrib["formId"] == "claim-review"
    outputs = task.findall("b:extensionElements/z:ioMapping/z:output", BPMN)
    assert {output.attrib["target"]: output.attrib["source"] for output in outputs} == {
        "approved": "=approved = true",
        "decision": '=if approved = true then "MANUAL_APPROVE" else "MANUAL_REJECT"',
    }
    gateway = next(flow.attrib["targetRef"] for flow in flows if flow.attrib["sourceRef"] == task.attrib["id"])
    jobs = service_task_types(workflow)
    assert {flow.findtext("b:conditionExpression", namespaces=BPMN): jobs[flow.attrib["targetRef"]]
            for flow in flows if flow.attrib["sourceRef"] == gateway} == {
        "=approved = true": "execute-payout", "=approved = false": "send-notification",
    }


def test_review_form_uses_worker_variables():
    form = json.loads((ROOT / "camunda/claim-review.form").read_text(encoding="utf-8"))
    assert form["id"] == "claim-review"
    approval = next(field for field in form["components"] if field.get("key") == "approved")
    assert approval["type"] == "checkbox" and approval["defaultValue"] is False
    text = "\n".join(field["text"] for field in form["components"] if field["type"] == "text")
    assert all(variable in text for variable in (
        "claim_id", "policy_id", "incident_date", "covered", "cited_articles", "summary", "review_reasons",
        "total_eur", "validation_passed", "validation_errors", "assessment_error",
        "risk_level", "risk_flags", "risk_rationale",
    ))


@pytest.mark.parametrize("incident_date", [None, "2026-11-20"])
def test_intake_worker_preserves_review_flag_after_model_retry(monkeypatch, incident_date):
    decision = IntakeDecision(
        covered=True, cited_articles=["Article 4"], confidence=0.99, summary="Covered.",
        incident_date_clear=True, incident_cause_clear=True, sufficient_policy_evidence=True,
        missing_information=[],
    )
    payload = agent.finalize_result({
        "incident_date": "2026-11-20", "reference_date": date(2026, 12, 13),
        "decision": decision, "had_error": True, "clauses": [{"article": "Article 4"}],
    })["result"].model_dump()
    assert payload["needs_human_review"] is True
    tasks = {}

    def register(task_type, timeout_ms):
        assert timeout_ms == 120_000

        def decorator(callback):
            tasks[task_type] = callback
            return callback
        return decorator

    worker = SimpleNamespace(task=register, work=AsyncMock())
    run_agent = Mock(return_value=payload.copy())
    channel = Mock()
    monkeypatch.setenv("ZEEBE_ADDRESS", "zeebe:26500")
    monkeypatch.setattr(intake_worker, "create_insecure_channel", channel)
    monkeypatch.setattr(intake_worker, "ZeebeWorker", lambda channel: worker)
    monkeypatch.setattr(intake_worker, "run_intake_agent", run_agent)
    asyncio.run(intake_worker.main())
    channel.assert_called_once_with(grpc_address="zeebe:26500")
    variables = {"incident_date": incident_date} if incident_date else {}
    result = asyncio.run(tasks["intake-agent"]("C002", "POL002", "Parking accident on 2026-11-20.", **variables))
    run_agent.assert_called_once_with(
        "C002", "POL002", "Parking accident on 2026-11-20.", incident_date=incident_date,
    )
    payload["intake_needs_review"] = payload.pop("needs_human_review")
    assert result == payload


def test_policy_worker_uses_configured_urls(monkeypatch):
    tasks = []
    worker = Mock(work=AsyncMock())
    worker.task.return_value = tasks.append
    channel = Mock()
    response = Mock()
    response.json.return_value = {"policy_active": True, "reason": "valid", "exists": True}
    client = AsyncMock()
    client.__aenter__.return_value = client
    client.post.return_value = response
    monkeypatch.setenv("BACKEND_URL", "http://backend:9001/")
    monkeypatch.setenv("ZEEBE_ADDRESS", "zeebe:26501")
    monkeypatch.setattr(policy_worker, "ZeebeWorker", Mock(return_value=worker))
    monkeypatch.setattr(policy_worker, "create_insecure_channel", channel)
    monkeypatch.setattr(policy_worker.httpx, "AsyncClient", Mock(return_value=client))

    asyncio.run(policy_worker.main())
    result = asyncio.run(tasks[0]("POL001", "2026-11-20"))

    channel.assert_called_once_with(grpc_address="zeebe:26501")
    client.post.assert_awaited_once_with(
        "http://backend:9001/policies/POL001/validate", json={"incident_date": "2026-11-20"},
    )
    assert result == {"policy_active": True, "policy_reason": "valid", "policy_exists": True}
