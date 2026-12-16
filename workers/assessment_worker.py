import asyncio

from pyzeebe import ZeebeWorker, create_insecure_channel

from agents.assessment_agent.agent import run_assessment_agent
from agents.assessment_agent.schemas import AssessmentResult


ZEEBE_ADDRESS = "localhost:26500"
# Allow MCP retrieval, three 30-second LLM attempts, and connection/cleanup overhead.
ASSESSMENT_TIMEOUT_MS = 300_000


async def main():
    channel = create_insecure_channel(grpc_address=ZEEBE_ADDRESS)
    worker = ZeebeWorker(channel)

    @worker.task(
        task_type="assessment-agent", timeout_ms=ASSESSMENT_TIMEOUT_MS,
        max_jobs_to_activate=1, max_running_jobs=1,
    )
    async def assessment_agent(claim_id: str, document_id: str) -> dict:
        print(f"Assessing repair document {document_id} for claim {claim_id}")
        result = AssessmentResult.model_validate(await asyncio.to_thread(
            run_assessment_agent, claim_id, document_id,
        ))
        if (result.claim_id, result.document_id) != (claim_id, document_id):
            raise ValueError("Assessment result identity mismatch")
        if result.assessment_failure_type == "technical":
            # PyZeebe's default handler fails the job and decrements its retries.
            # Even non-retryable technical faults must not complete as business results;
            # the finite BPMN retry budget eventually creates an incident for repair.
            raise RuntimeError(f"Assessment technical failure: {result.assessment_error}")
        if result.validation_passed and (
            result.assessment_needs_review or result.validation_errors or result.assessment_error
            or result.assessment_failure_type or result.assessment_suspicious_instructions
            or result.total_eur is None or result.total_eur <= 0
            or not (result.total_eur == result.declared_total_eur == result.calculated_total_eur)
        ):
            raise ValueError("Inconsistent assessment success result")
        if not result.validation_passed:
            # Unreadable PDFs keep their assessment_error and complete for review.
            # Neither process currently catches a BPMN error on this job type.
            result.total_eur = None
            result.assessment_needs_review = True
        # Schema serialization excludes arbitrary extra fields, including Intake flags.
        return result.model_dump(mode="json")

    print("Assessment worker started.")
    print("Waiting for assessment-agent jobs...")
    await worker.work()


if __name__ == "__main__":
    asyncio.run(main())
