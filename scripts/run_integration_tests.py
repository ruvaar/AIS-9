"""Run one disposable PostgreSQL/backend/MCP project. No host service URLs or ports."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
from uuid import uuid4

from dotenv import dotenv_values

from verify_assessment import DATA, DATASETS, answer_key, require_file, score

ROOT = Path(__file__).resolve().parents[1]


def evaluation_inputs(data_dir, dataset_name, cases):
    path = require_file(data_dir / DATASETS[dataset_name])
    answer_key(data_dir, dataset_name)
    dataset = json.loads(path.read_text(encoding="utf-8"))
    documents = {c["claim_id"]: c["repair_estimate_pdf"] for c in dataset["claims"]
                 if not cases or c["claim_id"] in cases}
    if not documents or (cases and set(cases) != set(documents)):
        raise ValueError("Unknown case in dataset")
    history_fields = ("claim_id", "policy_id", "incident_date", "incident_text", "estimate_pdf",
                      "estimate_sha256", "total_eur", "status", "decision")
    history = [{key: row[key] for key in history_fields} for row in dataset["historical_claims"]]

    # Bind only the required PDF directories, never the answer keys or runtime uploads.
    folders = set()
    for filename in [*documents.values(), *(row["estimate_pdf"] for row in history)]:
        relative = Path(filename).relative_to("data")
        if (relative.suffix != ".pdf" or ".." in relative.parts or
                relative.parts[0] not in {"estimates", "challenge_estimates"}):
            raise ValueError(f"Unexpected evaluation PDF path: {filename}")
        require_file(data_dir / relative)
        folders.add(relative.parts[0])
    mounts = [{"type": "bind", "source": (data_dir / folder).as_posix(),
               "target": f"/app/data/{folder}", "read_only": True} for folder in sorted(folders)]
    return {"documents": documents, "history": history}, mounts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", choices=DATASETS, help="Also evaluate an optional shared dataset")
    parser.add_argument("--data-dir", type=Path, default=DATA, help="Directory containing the optional JSON and PDFs")
    parser.add_argument("--live", action="store_true", help="Make real Assessment LLM calls")
    parser.add_argument("--case", action="append", help="Select a claim; repeat to rerun multiple cases")
    parser.add_argument("--interval", type=int, default=5, help="Minimum seconds between live cases (default: 5)")
    args = parser.parse_args()
    if (args.live or args.case) and not args.dataset:
        args.dataset = "primary"
    inputs = None
    override = None
    if args.dataset:
        try:
            inputs, mounts = evaluation_inputs(args.data_dir.resolve(), args.dataset, args.case)
        except (FileNotFoundError, ValueError) as exc:
            parser.error(str(exc))
        override = json.dumps({"services": {"runner": {"volumes": mounts}}})

    project = "ais9test-" + uuid4().hex[:12]
    env = {k: v for k, v in os.environ.items() if not k.startswith("COMPOSE_")}
    live_args = []
    if args.live:
        settings = dotenv_values(ROOT / ".env") | env
        if not settings.get("LLM_API_KEY"):
            parser.error("--live requires LLM_API_KEY")
        live_args = ["-e", "LIVE_ASSESSMENT=1", "-e", f"CASE_INTERVAL={args.interval}"]
        for key in ("LLM_API_KEY", "LLM_MODEL", "LLM_BASE_URL"):
            if settings.get(key):
                env[key] = settings[key]
                live_args.extend(["-e", key])  # don't expose credentials in process arguments

    def compose(*command, capture=False, check=True):
        return subprocess.run(
            ["docker", "compose", "--env-file", ".env.example", "-f", "compose.test.yaml",
             *(["-f", "-"] if override else []), "-p", project, *command],
            input=override, cwd=ROOT, env=env, text=True, check=check,
            stdout=subprocess.PIPE if capture else None,
        )

    report = ROOT / "reports" / project
    report.mkdir(parents=True, exist_ok=False)
    print(f"{args.dataset or 'Integration'} reports: {report}", flush=True)
    if inputs:
        (report / "inputs.json").write_text(json.dumps(inputs))
    # Validate resolved resource names before up OR down. Never target a user-provided project.
    config = json.loads(compose("config", "--format", "json", capture=True).stdout)
    if (config["name"] != project or set(config["services"]) != {"db", "backend", "runner"}
            or any(s.get("ports") or s.get("network_mode") for s in config["services"].values())
            or any(v["name"] != f"{project}_{name}" or v.get("external")
                   for group in ("volumes", "networks") for name, v in config[group].items())):
        raise RuntimeError("Unsafe Compose configuration")
    try:
        compose("up", "--build", "--wait", "--wait-timeout", "120")
        ids = compose("ps", "-q", capture=True).stdout.split()
        containers = json.loads(subprocess.check_output(["docker", "inspect", *ids]))
        for container in containers:
            if container["Config"]["Labels"]["com.docker.compose.project"] != project:
                raise RuntimeError("Unexpected container")
            for mount in container["Mounts"]:
                if mount["RW"] and mount["Destination"] != "/app/logs" and mount.get("Name") not in {
                    project + "_pgdata", project + "_documents"
                }:
                    raise RuntimeError("Unexpected writable mount")
        outcome = compose("exec", "-T", *live_args, "runner", "python", "-m", "pytest",
                          "-qs", "tests/integration", "--log-cli-level=WARNING",
                          "--junitxml=logs/tests.xml", check=False)
    finally:
        compose("down", "--volumes", "--rmi", "local", "--timeout", "5")
    if outcome.returncode or not inputs:
        return outcome.returncode
    return score(report, args.dataset, set(inputs["documents"]), args.live, args.data_dir)


if __name__ == "__main__":
    sys.exit(main())
