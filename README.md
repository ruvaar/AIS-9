# AIS-9 — Car Insurance Claims

University project with a Camunda 8 workflow, FastAPI backend, PostgreSQL/pgvector,
and a LangGraph Intake Agent using read-only MCP tools. All data is synthetic.
[Architecture](docs/architecture.svg); process models and screenshots are in `camunda/`.

## Setup

Requires Python 3.12, Docker Desktop with Linux containers, and Camunda 8 Run.
Run from the repository root in PowerShell:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
if (!(Test-Path .env)) { Copy-Item .env.example .env }
docker compose up -d --build
```

Set `LLM_API_KEY` and model settings in `.env` for intake. Backend docs:
<http://localhost:8001/docs>. PostgreSQL: `localhost:5433`, database/user `ais`,
default password `ais_local_only`. SQL seeds run when the database volume is first created.

Start Camunda separately with Zeebe on `localhost:26500`. Deploy `camunda/to-be.bpmn`,
`camunda/claim-decision.dmn` and `camunda/claim-review.form`. Then run each command
in a separate terminal:

```powershell
.\.venv\Scripts\python.exe -m mcp_server.server
.\.venv\Scripts\python.exe -m workers.policy_worker
.\.venv\Scripts\python.exe -m workers.intake_worker
```

MCP listens at <http://localhost:8000/mcp>. Set `DATA_MODE=live` in `.env` to use
backend policies (`POL001`–`POL006`) and `data/insurance_terms.pdf` for retrieval.
PDF article embeddings are cached in memory; restart MCP after changing the PDF
or embedding settings. The PDF is used for CASCO policies. `DATA_MODE=mock` keeps
the legacy JSON/text fixtures. Both modes call the model provider.

## Tests

```powershell
# Offline tests
.\.venv\Scripts\python.exe -m pytest -q -ra --ignore=tests/test_smoke.py
# Model tests: stop MCP on port 8000 first; the tests start their own server
.\.venv\Scripts\python.exe -m pytest tests/test_smoke.py -q -ra
# Live backend checks: requires the running Compose stack
.\.venv\Scripts\python.exe scripts/verify_api.py
# Live policy + PDF + agent checks: requires backend, MCP in live mode and model access
.\.venv\Scripts\python.exe scripts/verify_intake.py
```

## Status

Policy lookup, incident-date validation and MCP retrieval over the terms PDF are
implemented. Claims/document APIs and the remaining workflow stages are unfinished.
Intake's current-status check still needs handling for historical claims.
The full workflow has not been verified.
