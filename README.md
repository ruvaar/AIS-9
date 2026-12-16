# AIS-9 — Car Insurance Claims

University project with a Camunda 8 workflow, FastAPI backend, PostgreSQL/pgvector,
and LangGraph Intake, Assessment and Risk agents using six read-only MCP tools.
All data is synthetic.
[Architecture](docs/architecture.svg); process models and screenshots are in `camunda/`.

## Setup

Requires Python 3.12, Docker Desktop with Linux containers, and Camunda 8 Run.
Run from the repository root in PowerShell with your Conda or venv environment
activated in each terminal. For a new venv, run `py -3.12 -m venv .venv`, then
`.\.venv\Scripts\Activate.ps1`. 

```powershell
python -s -m pip install -r requirements.txt
if (!(Test-Path .env)) { Copy-Item .env.example .env }
docker compose up -d --build
```

Set `LLM_API_KEY`, `LLM_BASE_URL`, `LLM_MODEL` and `EMBEDDING_MODEL` in `.env`
for your provider. Backend docs:
<http://localhost:8001/docs>. PostgreSQL: `localhost:5433`, database/user `ais`,
default password `ais_local_only`. The initial volume has sample policies and
business history but **no repair estimates**. API use does not require Camunda or an LLM.

For an existing policy database, apply the document and claim scripts in place
after Compose starts. They preserve existing records; keep the volume.

```powershell
docker compose exec -T db sh -c 'for f in /docker-entrypoint-initdb.d/0[34]_*.sql; do psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" -f "$f" || exit 1; done'
```

Start Camunda separately with Zeebe on `localhost:26500`. Run each command
in a separate terminal:

```powershell
python -s -m mcp_server.server
python -s -m workers.policy_worker
python -s -m workers.intake_worker
python -s -m workers.assessment_worker
python -s -m workers.risk_worker
```

To deploy the full process, use Camunda Modeler with endpoint
`http://localhost:8080/v2/` and authentication `None`. Deploy `camunda/to-be.bpmn`,
`camunda/claim-decision.dmn` and `camunda/claim-review.form`.

MCP listens at <http://localhost:8000/mcp>. Policies come from the backend
(`POL001`–`POL006`); terms come from `data/insurance_terms.pdf`.
PDF article embeddings are cached in memory; restart MCP after changing the PDF
or embedding settings. The PDF is used for CASCO policies. Retrieval and all
three agents call the configured model provider.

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

Policy, document and claim APIs and the three agents are implemented.
The parallel workflow still needs to supply Assessment's `document_id` and Risk's
`estimate_hash` (document metadata `sha256_hash`) and combine review flags before
the DMN. Payout and notification workers are unfinished.
Intake accepts expired policies when the incident date was within the policy period.
DMN escalates decisions when `needs_human_review` is true, missing or invalid.
Automatic decisions require `needs_human_review=false` and the other rule conditions.
The full workflow has not been verified.
