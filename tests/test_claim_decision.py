import asyncio
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
import xml.etree.ElementTree as ET

import pytest

from agents.intake_agent import agent
from agents.intake_agent.schemas import IntakeDecision
from workers import intake_worker


ROOT = Path(__file__).resolve().parents[1]
DMN = {"d": "https://www.omg.org/spec/DMN/20191111/MODEL/"}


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
    assert set(automatic) == {'"AUTO_APPROVE"', '"AUTO_REJECT"'}
    assert all(value == "-" for value in entries(rules[-1]))
    assert rules[-1].findtext("d:outputEntry/d:text", namespaces=DMN) == '"ESCALATE_ADJUSTER"'


def test_escalation_still_routes_to_the_existing_review_form():
    ns = {"b": "http://www.omg.org/spec/BPMN/20100524/MODEL", "z": "http://camunda.org/schema/zeebe/1.0"}
    process = ET.parse(ROOT / "camunda/to-be.bpmn")
    decision = process.find(".//z:calledDecision", ns)
    assert decision.attrib == {"decisionId": "claim-decision", "resultVariable": "decision"}
    flow = next(flow for flow in process.findall(".//b:sequenceFlow", ns)
                if flow.findtext("b:conditionExpression", namespaces=ns) == '=decision = "ESCALATE_ADJUSTER"')
    task = process.find(f".//b:userTask[@id='{flow.attrib['targetRef']}']", ns)
    assert task.find(".//z:formDefinition", ns).attrib["formId"] == "claim-review"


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

    def register(task_type):
        def decorator(callback):
            tasks[task_type] = callback
            return callback
        return decorator

    worker = SimpleNamespace(task=register, work=AsyncMock())
    run_agent = Mock(return_value=payload)
    monkeypatch.setattr(intake_worker, "create_insecure_channel", lambda **kwargs: object())
    monkeypatch.setattr(intake_worker, "ZeebeWorker", lambda channel: worker)
    monkeypatch.setattr(intake_worker, "run_intake_agent", run_agent)
    asyncio.run(intake_worker.main())
    variables = {"incident_date": incident_date} if incident_date else {}
    result = asyncio.run(tasks["intake-agent"]("C002", "POL002", "Parking accident on 2026-11-20.", **variables))
    run_agent.assert_called_once_with(
        "C002", "POL002", "Parking accident on 2026-11-20.", incident_date=incident_date,
    )
    assert result == payload
    assert result["needs_human_review"] is True and result["confidence"] == 0.99
    assert result["review_reasons"] == ["llm_retry"]
