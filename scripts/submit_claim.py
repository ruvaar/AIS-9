import argparse
import asyncio
import json
import os
from datetime import date
from pathlib import Path

import httpx
from pyzeebe import ZeebeClient, create_insecure_channel
from pyzeebe.errors import PyZeebeError

ROOT = Path(__file__).resolve().parents[1]
PROCESS_ID = "Process_0q2h1iz"


async def submit(claim: dict, pdf: Path) -> int:
    backend_url = os.getenv("BACKEND_URL", "http://localhost:8001")
    async with httpx.AsyncClient(base_url=backend_url, timeout=35.0) as client:
        with pdf.open("rb") as file:
            upload = await client.post("/documents/upload", data={"claim_id": claim["claim_id"]},
                                       files={"file": (pdf.name, file, "application/pdf")})
        document = upload.raise_for_status().json()
        document_id = document["document_id"]
        variables = {**claim, "estimate_hash": document["sha256_hash"]}
        response = await client.post("/claims", json=variables)
        response.raise_for_status()

    channel = create_insecure_channel(grpc_address=os.getenv("ZEEBE_ADDRESS", "localhost:26500"))
    try:
        result = await ZeebeClient(channel).run_process(
            PROCESS_ID, variables={**variables, "document_id": document_id},
        )
        return result.process_instance_key
    except PyZeebeError as exc:
        raise SystemExit(f"Claim {claim['claim_id']} was saved. Camunda start failed: {exc}") from exc
    finally:
        await channel.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="Upload, store, and start a claim in Camunda.")
    parser.add_argument("--case", help="Claim ID from the 30-case evaluation dataset")
    parser.add_argument("--claim-id")
    parser.add_argument("--policy-id")
    parser.add_argument("--date", type=date.fromisoformat)
    parser.add_argument("--text")
    parser.add_argument("--pdf", type=Path)
    args = parser.parse_args()

    try:
        if args.case:
            if any(value is not None for value in (args.claim_id, args.policy_id, args.date, args.text, args.pdf)):
                parser.error("--case must be used on its own")
            dataset = json.loads((ROOT / "data/eval_dataset_30.json").read_text(encoding="utf-8"))
            case = next((row for row in dataset["claims"] if row["claim_id"] == args.case), None)
            if case is None:
                parser.error(f"Unknown case {args.case}")
            claim = {key: case[key] for key in ("claim_id", "policy_id", "incident_date")}
            claim["incident_text"] = case["incident_description"]
            pdf = ROOT / case["repair_estimate_pdf"]
        else:
            if not all((args.claim_id, args.policy_id, args.date, args.text, args.pdf)):
                parser.error("Supply --case or all of --claim-id, --policy-id, --date, --text and --pdf")
            claim = {"claim_id": args.claim_id, "policy_id": args.policy_id,
                     "incident_date": args.date.isoformat(), "incident_text": args.text}
            pdf = args.pdf
        print(f"processInstanceKey={asyncio.run(submit(claim, pdf))}")
    except (httpx.HTTPError, OSError, ValueError, KeyError) as exc:
        parser.exit(1, f"Submission failed: {exc}\n")


if __name__ == "__main__":
    main()
