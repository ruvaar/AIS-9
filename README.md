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
default password `ais_local_only`. SQL seeds run when the database volume is first created.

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

## Tests

```powershell
# Offline by default; set $env:RUN_DOCUMENTS_DB_TESTS='1' to include seeded PostgreSQL
python -s -m pytest -q -ra
# Live backend checks: requires the running Compose stack
python -s scripts/verify_api.py
# Live policy + PDF + agent checks: requires backend, MCP and model access
python -s scripts/verify_intake.py
python -s scripts/verify_assessment.py
# Live worker checks: requires Camunda, backend, MCP, policy/intake workers and model access
# Deploys the current DMN and two test processes automatically
python -s scripts/verify_workers.py
# DMN checks: run after verify_workers.py or deploy the DMN in Modeler
python -s scripts/verify_decision.py
```

## Status

Policy, document and claim APIs and the three agents are implemented.
The parallel workflow still needs to supply Assessment's `document_id` and Risk's
`estimate_hash` (document metadata `sha256_hash`) and combine review flags before
the DMN. Payout and notification workers are unfinished.
Intake's current-status check still needs handling for historical claims.
DMN escalates decisions when `needs_human_review` is true, missing or invalid.
Automatic decisions require `needs_human_review=false` and the other rule conditions.
The full workflow has not been verified.
