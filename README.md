# AIS-9 — Car Insurance Claims

University project with a Camunda 8 workflow, FastAPI backend, PostgreSQL/pgvector,
and a LangGraph Intake Agent using read-only MCP tools. All data is synthetic.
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
default password `ais_local_only`. SQL seeds run when the database volume is first created.

Start Camunda separately with Zeebe on `localhost:26500`. Run each command
in a separate terminal:

```powershell
python -s -m mcp_server.server
python -s -m workers.policy_worker
python -s -m workers.intake_worker
```

To deploy the full process, use Camunda Modeler with endpoint
`http://localhost:8080/v2/` and authentication `None`. Deploy `camunda/to-be.bpmn`,
`camunda/claim-decision.dmn` and `camunda/claim-review.form`.

MCP listens at <http://localhost:8000/mcp>. Policies come from the backend
(`POL001`–`POL006`); terms come from `data/insurance_terms.pdf`.
PDF article embeddings are cached in memory; restart MCP after changing the PDF
or embedding settings. The PDF is used for CASCO policies. Retrieval and intake
call the configured model provider.

## Tests

```powershell
# Offline tests
python -s -m pytest -q -ra
# Live backend checks: requires the running Compose stack
python -s scripts/verify_api.py
# Live policy + PDF + agent checks: requires backend, MCP and model access
python -s scripts/verify_intake.py
# Live worker checks: requires Camunda, backend, MCP, both workers and model access
# Deploys the current DMN and two test processes automatically
python -s scripts/verify_workers.py
# DMN checks: run after verify_workers.py or deploy the DMN in Modeler
python -s scripts/verify_decision.py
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

Policy lookup, incident-date validation and MCP retrieval over the terms PDF are
implemented. Policy/intake workers and the DMN have passed live Camunda checks.
Claims/document APIs and assessment, risk, payout and notification workers are unfinished.
Intake's current-status check still needs handling for historical claims.
DMN escalates decisions when `needs_human_review` is true, missing or invalid.
Automatic decisions require `needs_human_review=false` and the other rule conditions.
The full workflow has not been verified.
