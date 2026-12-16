import asyncio
import json
from pathlib import Path
import threading
from unittest.mock import AsyncMock, Mock
import xml.etree.ElementTree as ET

import pytest
from pyzeebe import Job, JobController, ZeebeTaskRouter

from agents.assessment_agent.agent import failure
from agents.assessment_agent.schemas import AssessmentResult
from agents.assessment_agent.validation import validate_result
from workers import assessment_worker


ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def task(monkeypatch):
    # Real PyZeebe registration and job handler, with no gateway/network.
    router = ZeebeTaskRouter()
    router.work = AsyncMock()
    channel = Mock()
    monkeypatch.setenv("ZEEBE_ADDRESS", "zeebe:26500")
    monkeypatch.setattr(assessment_worker, "create_insecure_channel", channel)
    monkeypatch.setattr(assessment_worker, "ZeebeWorker", lambda channel: router)
    asyncio.run(assessment_worker.main())
    channel.assert_called_once_with(grpc_address="zeebe:26500")
    router.work.assert_awaited_once()
    assert len(router.tasks) == 1
    return router.tasks[0]


@pytest.fixture
def payload():
    return AssessmentResult(
        claim_id="C001", document_id="upload-example", workshop_name="Example Workshop",
        estimate_number="upload-example", currency="EUR",
        line_items=[{"description": "Repair", "amount": "850.00"}],
        declared_total="850.00", assessment_confidence=0.97, ambiguities=[], missing_information=[],
        declared_total_eur=850, calculated_total_eur=850, total_eur=850,
        validation_passed=True, assessment_needs_review=False,
    ).model_dump(mode="json")


def make_job(retries=3):
    return Job(
        key=1, type="assessment-agent", process_instance_key=2,
        bpmn_process_id="ais9-assessment-test", process_definition_version=1,
        process_definition_key=3, element_id="AssessmentTask", element_instance_key=4,
        custom_headers={}, worker="test", retries=retries, deadline=0,
        variables={"claim_id": "C001", "document_id": "upload-example",
                   "confidence": 0.9, "needs_human_review": True, "covered": True},
    )


def test_registration_timeout_and_input_boundary(task):
    assert task.type == "assessment-agent"
    assert set(task.config.variables_to_fetch) == {"claim_id", "document_id"}
    assert task.config.timeout_ms == 120_000
    assert task.config.max_jobs_to_activate == task.config.max_running_jobs == 1
    assert task.config.exception_handler is None  # Standard PyZeebe failure/retry handling.


def test_agent_runs_off_event_loop_and_returns_json(task, payload, monkeypatch):
    event_loop_thread = threading.get_ident()
    agent_threads = []

    def run_agent(claim_id, document_id):
        agent_threads.append(threading.get_ident())
        assert (claim_id, document_id) == ("C001", "upload-example")
        # Extra variables are not propagated into the process.
        return payload | {"confidence": 0, "needs_human_review": False, "covered": False}

    monkeypatch.setattr(assessment_worker, "run_assessment_agent", run_agent)
    adapter = AsyncMock()
    job = make_job()
    asyncio.run(task.job_handler(job, JobController(job, adapter)))
    output = adapter.complete_job.call_args.kwargs["variables"]
    assert output == payload
    assert agent_threads[0] != event_loop_thread
    json.dumps(output, allow_nan=False)
    assert not {"confidence", "needs_human_review", "covered", "error", "review_reasons"} & output.keys()
    adapter.fail_job.assert_not_awaited()


@pytest.mark.parametrize("error", [
    "declared_total_mismatch", "missing_declared_total", "ambiguous_information", "prompt_injection_attempt",
])
def test_business_failures_complete_as_review_results(task, payload, monkeypatch, error):
    # Even stale success fields must not escape when validation has failed.
    payload.update(validation_passed=False, validation_errors=[error], assessment_failure_type="document",
                   assessment_suspicious_instructions=error == "prompt_injection_attempt")
    monkeypatch.setattr(assessment_worker, "run_assessment_agent", Mock(return_value=payload))
    adapter = AsyncMock()
    job = make_job()
    asyncio.run(task.job_handler(job, JobController(job, adapter)))
    output = adapter.complete_job.call_args.kwargs["variables"]
    assert output["assessment_needs_review"] and output["total_eur"] is None
    assert output["validation_errors"] == [error]
    assert output["assessment_error"] is None
    assert output["assessment_suspicious_instructions"] == (error == "prompt_injection_attempt")
    adapter.throw_error.assert_not_awaited()
    adapter.fail_job.assert_not_awaited()


@pytest.mark.parametrize("error", [
    "UNREADABLE_PDF", "EMPTY_TEXT", "ENCRYPTED_PDF", "empty_document", "DOCUMENT_UNAVAILABLE",
])
def test_unreadable_or_missing_document_keeps_reason_without_uncaught_bpmn_error(task, monkeypatch, error):
    job = make_job()
    result = validate_result({**job.variables, **failure(error)})["result"].model_dump(mode="json")
    monkeypatch.setattr(assessment_worker, "run_assessment_agent", Mock(return_value=result))
    adapter = AsyncMock()
    asyncio.run(task.job_handler(job, JobController(job, adapter)))
    adapter.complete_job.assert_awaited_once()
    output = adapter.complete_job.call_args.kwargs["variables"]
    assert output["assessment_failure_type"] == "document"
    assert output["assessment_error"] == error and output["validation_errors"] == [error]
    assert output["assessment_needs_review"] and not output["validation_passed"]
    assert output["total_eur"] is None and not output["assessment_retryable"]
    assert not {"confidence", "needs_human_review", "covered"} & output.keys()
    adapter.fail_job.assert_not_awaited()
    adapter.throw_error.assert_not_awaited()


@pytest.mark.parametrize("retries", [3, 1])
@pytest.mark.parametrize("error,retryable", [
    ("BACKEND_UNAVAILABLE", True),  # Includes database 503 responses.
    ("mcp_document_failed", True), ("OCR_UNAVAILABLE", True), ("OCR_FAILED", True),
    ("EXTRACTION_TIMEOUT", True), ("assessment_extraction_failed", True),
    ("assessment_extraction_failed", False), ("BACKEND_ERROR", False),
])
def test_technical_failures_use_real_pyzeebe_retry_handler(task, monkeypatch, retries, error, retryable):
    job = make_job(retries)
    state = {**job.variables, **failure(error, technical=True, retryable=retryable)}
    result = validate_result(state)["result"].model_dump(mode="json")
    monkeypatch.setattr(assessment_worker, "run_assessment_agent", Mock(return_value=result))
    adapter = AsyncMock()
    asyncio.run(task.job_handler(job, JobController(job, adapter)))
    adapter.complete_job.assert_not_awaited()
    adapter.fail_job.assert_awaited_once()
    assert adapter.fail_job.call_args.kwargs["retries"] == retries - 1
    assert error in adapter.fail_job.call_args.kwargs["message"]
    assert adapter.fail_job.call_args.kwargs["variables"] == {}
    adapter.throw_error.assert_not_awaited()


@pytest.mark.parametrize("bad_result", [{}, {"claim_id": "WRONG"}])
def test_bad_result_fails_job_instead_of_overwriting_process(task, payload, monkeypatch, bad_result):
    result = payload | bad_result if bad_result else {}
    monkeypatch.setattr(assessment_worker, "run_assessment_agent", Mock(return_value=result))
    adapter = AsyncMock()
    job = make_job()
    asyncio.run(task.job_handler(job, JobController(job, adapter)))
    adapter.complete_job.assert_not_awaited()
    adapter.fail_job.assert_awaited_once()


def test_unexpected_agent_exception_fails_job(task, monkeypatch):
    monkeypatch.setattr(assessment_worker, "run_assessment_agent", Mock(side_effect=RuntimeError("Failed")))
    adapter = AsyncMock()
    job = make_job()
    asyncio.run(task.job_handler(job, JobController(job, adapter)))
    adapter.complete_job.assert_not_awaited()
    adapter.fail_job.assert_awaited_once()


@pytest.mark.parametrize("change", [
    {"total_eur": float("nan")}, {"total_eur": -1}, {"total_eur": None},
    {"assessment_needs_review": True}, {"validation_errors": ["missing_total"]},
    {"calculated_total_eur": 900}, {"assessment_failure_type": "document"},
    {"total_eur": 0, "declared_total_eur": 0, "calculated_total_eur": 0},
    {"assessment_suspicious_instructions": True},
])
def test_inconsistent_success_never_completes_job(task, payload, monkeypatch, change):
    monkeypatch.setattr(assessment_worker, "run_assessment_agent", Mock(return_value=payload | change))
    adapter = AsyncMock()
    job = make_job()
    asyncio.run(task.job_handler(job, JobController(job, adapter)))
    adapter.complete_job.assert_not_awaited()
    adapter.fail_job.assert_awaited_once()


def test_isolated_bpmn_matches_worker_and_main_job_type():
    ns = {"b": "http://www.omg.org/spec/BPMN/20100524/MODEL", "z": "http://camunda.org/schema/zeebe/1.0",
          "di": "http://www.omg.org/spec/BPMN/20100524/DI"}
    model = ET.parse(ROOT / "camunda/tests/assessment-test.bpmn")
    process = model.find("b:process", ns)
    assert process.attrib == {"id": "ais9-assessment-test", "isExecutable": "true"}
    start, task, end = [process.find(f"b:{tag}", ns) for tag in ("startEvent", "serviceTask", "endEvent")]
    assert task.find(".//z:taskDefinition", ns).attrib == {"type": "assessment-agent", "retries": "3"}
    assert {(f.attrib["sourceRef"], f.attrib["targetRef"]) for f in process.findall("b:sequenceFlow", ns)} == {
        (start.attrib["id"], task.attrib["id"]), (task.attrib["id"], end.attrib["id"]),
    }
    assert len(process.findall("b:serviceTask", ns)) == 1
    assert model.find(".//di:BPMNPlane", ns).attrib["bpmnElement"] == process.attrib["id"]
    main = ET.parse(ROOT / "camunda/to-be.bpmn")
    assert any(t.attrib["type"] == "assessment-agent" for t in main.findall(".//z:taskDefinition", ns))
