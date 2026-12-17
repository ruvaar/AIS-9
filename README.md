# AIS-9 — Car Insurance Claims

University project with a Camunda 8 workflow, FastAPI backend, PostgreSQL/pgvector,
and LangGraph Intake, Assessment and Risk agents using six read-only MCP tools.
All data is synthetic.
[Architecture](docs/architecture.svg); process models and screenshots are in `camunda/`.

## Run End-to-End (Docker)

Requires Python 3.12 and Docker Desktop with Linux containers. From the repo
root in PowerShell, create and activate a virtual environment and copy the
configuration template if needed.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
if (!(Test-Path .env)) { Copy-Item .env.example .env }
```

Set `LLM_API_KEY` in `.env` and adjust `LLM_BASE_URL`, `LLM_MODEL`, and
`EMBEDDING_MODEL` for your provider. Compose starts PostgreSQL (`:5433`),
[FastAPI](http://localhost:8001/docs) (`:8001`), MCP (`:8000`), Camunda 8.10
(`:8080` for HTTP and `:26500` for Zeebe gRPC), and all six workers.

```powershell
docker compose up -d --build --wait
python scripts/deploy_camunda.py
```

The deploy command installs the BPMN, DMN, and Tasklist form. For a clean reset
of a disposable stack, run `docker compose down -v && docker compose up -d --build`
in Bash or PowerShell 7, or run the two commands separately in Windows PowerShell.
`down -v` deletes the PostgreSQL and Camunda volumes. Wait for the services to
be ready and redeploy after a reset.

Submit through the [customer claim form](http://localhost:8001/) or use the CLI:

```powershell
python scripts/submit_claim.py --case C001
```

Use the process instance key in [Operate](http://localhost:8080/operate) to
follow the workflow. Open [Tasklist](http://localhost:8080/tasklist) for adjuster
review and receipt acknowledgment. Sign in to either UI with `demo` / `demo`.

Run the live checks with `python scripts/verify_e2e.py`. It creates fresh claims,
uses the configured model provider, and checks routing, payout idempotency, and
agent traces. `DATABASE_URL` must point to the Compose PostgreSQL instance.
Run the offline suite with `python -s -m pytest`.

- **Host fallback.** Start Camunda 8 Run and run `docker compose up -d db`. In separate terminals, run `python -m uvicorn backend.main:app --port 8001` and `python -m mcp_server.server`.
- With `PYTHONPATH` set to the repo root, run `python workers/run_all.py` in another terminal.

## Submit a repair estimate

Use the upload form in Swagger or submit an actual PDF in PowerShell:

```powershell
$doc = curl.exe -fsS -F 'claim_id=demo-1' -F 'file=@estimate.pdf;type=application/pdf' http://localhost:8001/documents/upload | ConvertFrom-Json
Invoke-RestMethod "http://localhost:8001/documents/demo-1/text?document_id=$($doc.document_id)"
# With MCP running, read the same document without calling a model:
python -s scripts/verify_repair_estimate.py demo-1 $doc.document_id
```

Keep the returned `document_id` for Assessment and `sha256_hash` for Risk.
Compose persists the original file in `./data/uploads`; a host backend defaults
to the same folder (`DOCUMENT_STORAGE_DIR`). PostgreSQL stores metadata and
successful text extraction. See [Document processing](docs/assessment.md)
for existing installations, OCR settings, limits, validation and evaluation rules.

## Tests

```powershell
# Offline, no Docker, model key or installed Tesseract required
python -s -m pytest -q -ra
# Isolated PostgreSQL + API + MCP, no model calls or evaluation files
python -s scripts/run_integration_tests.py
```

Optional Assessment evaluation uses the shared datasets in `data/`.
Alternatively, add `--data-dir "D:/external/data"`
to point to an existing external data directory. Missing inputs are reported
before Docker starts. Run each set separately:

```powershell
python -s scripts/run_integration_tests.py --dataset primary
python -s scripts/run_integration_tests.py --dataset challenge
# Opt-in live Assessment, using configured credentials (billable)
python -s scripts/run_integration_tests.py --live --dataset primary
python -s scripts/run_integration_tests.py --live --dataset challenge
```

Each command using the runner creates a new Compose project, waits for health
checks and removes only its own containers, volumes and network in a finally
block. No host ports or running development services are needed. Find JUnit
and any evaluation results under `reports/ais9test-*/`. A failed comparison
exits nonzero. Repeat `--case` to rerun selected inputs in one project
(e.g. `--dataset primary --live --case C015 --case C026`). Live cases start
at least five seconds apart by default; adjust `--interval` for provider quotas.

The existing `verify_api.py`, `verify_intake.py`, `verify_workers.py` and
`verify_decision.py` are manual tools for a configured stack, not part of this
runner. The worker check deploys processes and creates instances. Do not run
it as an automated test against the normal environment.

```powershell
# Manual smoke checks only, on a dedicated local stack
python -s scripts/verify_api.py       # backend
python -s scripts/verify_intake.py    # backend, MCP and model access
python -s scripts/verify_workers.py   # also Camunda and policy/intake workers
python -s scripts/verify_decision.py  # after DMN deployment
```

## Evaluation data

`data/eval_dataset_30.json` contains 30 synthetic claims with expected results;
the estimate PDFs in `data/estimates/` are generated from it with
`python -s scripts/generate_estimates.py`. See
[docs/evaluation_dataset.md](docs/evaluation_dataset.md). The manual AS-IS
baseline procedure is in [docs/as_is_baseline.md](docs/as_is_baseline.md).

A separate 15-case challenge set (C031–C045) tests harder, more realistic
claims. Its inputs (`data/eval_dataset_challenge_15.json`) and answer key
(`data/eval_dataset_challenge_15_answer_key.json`) are kept in separate files;
the PDFs in `data/challenge_estimates/` come from
`python -s scripts/generate_challenge_estimates.py`. See
[docs/challenge_dataset.md](docs/challenge_dataset.md) and, for the second
manual session, [docs/as_is_challenge_session.md](docs/as_is_challenge_session.md).

## Status

The workflow runs policy validation, three parallel agents, DMN routing,
adjuster review, and simulated payout and notification. Agent traces are written
to `logs/agent_runs.jsonl`.
Intake accepts expired policies when the incident date was within the policy period.
DMN escalates decisions when `needs_human_review` is true, missing or invalid.
Automatic decisions require `needs_human_review=false` and the other rule conditions.
