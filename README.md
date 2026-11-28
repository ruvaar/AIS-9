# AIS Group 9 — Car Insurance Claims

MSc project for Architecture of Information Systems for Digital Transformation,
University of Ljubljana. Type A: agent-assisted business process transformation.
Initial milestone: **29 November 2026**.

Manual claims handling repeats policy checks, policy-term searches and repair
estimate transcription. Our target is a locally runnable demonstration that
automates simple car damage claims and sends uncertain cases to an adjuster.
All policies and claims are synthetic; payments and notifications will be simulated.

## Current status

Latest offline verification, 28 November 2026: **26 tests passed, 15 skipped**,
excluding the provider-dependent `tests/test_smoke.py`. Dependency checks,
Compose configuration validation, worker imports and MCP tool schema checks
passed. Live database/API, Camunda execution and model calls have not been
verified together. Earlier backend results are recorded in
[verification.md](docs/verification.md).

## Scope and architecture

![Planned system architecture; highlighted boxes identify the milestone scope](docs/architecture.svg)

[Editable draw.io source](docs/architecture.drawio) · [PNG for reports](docs/architecture.png).
The diagram shows the complete target; highlighted components identify this
milestone's implementation scope, not an end-to-end running system.

The target covers CASCO/liability car damage with a workshop repair-estimate PDF.
It excludes bodily injury, legal disputes, photo-based damage estimation and real
bank/email integrations.

| Component | Responsibility |
| --- | --- |
| Customer form / Camunda Tasklist | Claim submission / human adjuster review; planned |
| Camunda 8, BPMN and DMN | Process state, execution order, job retries, decisions and human tasks |
| Intake / Assessment / Risk agents | Bounded coverage analysis / planned PDF-OCR extraction and fraud indicators |
| Read-only MCP server | Explicit tool allowlist adapting backend reads for agents |
| One FastAPI backend | Five logical modules: policy, claims, documents, payment, notification |
| One PostgreSQL 16 database + pgvector | Five matching logical schemas; persistent business records and planned policy embeddings |
| Synthetic data and evaluation | Fixtures, integration tests and measured results |

Camunda workers call deterministic backend REST operations directly, including
policy validation and future simulated payments/notifications. Agents return
structured results through workers; LangGraph owns only agent-level execution.
Agents never authorize payments, write business data or decide workflow order.

One modular monolith reduces deployment and debugging effort while keeping module
responsibilities visible. Schemas organize data; they are not independent security
boundaries. Camunda already supplies durable jobs and process monitoring, so Kafka
adds no needed capability here. Kubernetes and separate microservices would add
operational work without helping this small local demonstration.

MCP keeps the agent-facing capability set small. Read-only tool annotations are
metadata, **not authorization enforcement**. An allowlist, constrained adapters and
eventually service credentials/network restrictions must enforce the intended
boundary. Production authentication and authorization are outside this milestone.

## Technology and current status

The backend implements FastAPI policy retrieval, deterministic incident-date
validation and a database-backed health check. Docker Compose initializes five
PostgreSQL schemas, pgvector and six synthetic policies. Claims, documents,
payment and notification are package/schema placeholders. The dataset contains a
12-article PDF and ten claims; fifteen integration cases are skipped placeholders.
Backend-only verification on 27 November 2026:
**26 pytest passes, 15 skips; 26 live HTTP checks pass**, including all ten sample
claims. [Verification evidence and limitations](docs/verification.md).

The backend Docker image and local development environment both install
[requirements.txt](requirements.txt), which contains the backend, MCP/intake,
worker and test dependencies. Use Python 3.12. Earlier backend runtime versions
are listed in [verification.md](docs/verification.md). Image tags
`python:3.12-slim` and `pgvector/pgvector:pg16` follow patch releases.

The MCP/intake code uses FastMCP from the Python MCP SDK, Streamable HTTP
on port 8000, LangGraph and Pydantic. Its configuration defaults to Gemini through
an OpenAI-compatible API, `gemini-embedding-001` with 768 dimensions and Intake tools
`get_policy_details(policy_id)` and
`search_policy_terms(query, coverage_type, top_k=4)`. PDF ingestion and live terms
search remain unfinished. Provider/model access and end-to-end execution still
require verification.

## Repository and local setup

```text
data/insurance_terms.pdf      Synthetic policy terms
data/sample_claims.json       Ground truth for ten claims
tests/                       Existing data checks and skipped integration scaffolds
tests/test_policy_api.py     Executable policy API contract tests
backend/                     One FastAPI app with five module packages
agents/                      LangGraph Intake Agent and model configuration
mcp_server/                  Two read-only tools and mock/live adapters
camunda/                     BPMN, DMN, review form and Operate screenshots
workers/                     Policy validation and Intake Agent pyzeebe workers
db/init/                     New-volume SQL initialization
docs/                        Editable architecture and exports
scripts/verify_api.py        Repeatable live checks against the seeded stack
compose.yaml                 PostgreSQL + backend, persistent database volume
README.md                    Team architecture, setup and contracts
```

Use Docker Desktop with Linux containers and Docker Compose v2. From this
repository, create `.env` from `.env.example` on first setup and fill in the model
API key if using intake. Preserve an existing `.env` and add missing settings
from the example. The backend can use its synthetic defaults. Then:

```powershell
docker compose config --quiet
docker compose up -d --build
```

Host ports are backend **8001**, MCP **8000**, database **5433** (container
PostgreSQL 5432). Only loopback ports are published. Defaults are synthetic local
credentials, not production secrets. Do not commit `.env`.

For host development with Python 3.12:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
docker compose up -d db
docker compose stop backend
.\.venv\Scripts\python.exe -m uvicorn backend.main:app --port 8001 --reload
```

Run either the host backend or Compose backend on port 8001, not both. Linux/macOS
can use `python3.12` and `.venv/bin/python`. SQL in `db/init` runs automatically
only for a new database volume. Preserve existing volumes; there is no need to
delete one to apply additive SQL. Reapply schema/seed scripts without deleting data:

```powershell
Get-Content db/init/01_schema.sql -Raw | docker compose exec -T db psql -v ON_ERROR_STOP=1 -U ais -d ais
Get-Content db/init/02_seed_policies.sql -Raw | docker compose exec -T db psql -v ON_ERROR_STOP=1 -U ais -d ais
```

Seed insertion preserves existing policy IDs. Substitute your configured user
and database if overriding defaults. A host backend's `DATABASE_URL` must match
any credential/port changes. `docker compose down` stops the stack and preserves
its volume. No LLM key is required for this backend.

### MCP and Camunda workers

Install the combined host environment using the Python 3.12 commands above.
Start these commands in separate terminals from the repository root:

```powershell
.\.venv\Scripts\python.exe -m mcp_server.server
.\.venv\Scripts\python.exe -m workers.policy_worker
.\.venv\Scripts\python.exe -m workers.intake_worker
```

The workers connect to a locally running Zeebe gateway at `localhost:26500`;
the policy worker calls the backend on port 8001. Start Camunda 8 Run separately
before starting the workers. Deploy the BPMN/DMN/form
files from `camunda/`; `camunda/tests/intake-test.bpmn` isolates the intake task.
Policy jobs need `policy_id` and `incident_date`; intake jobs need `claim_id`,
`policy_id` and `incident_text`.

`DATA_MODE=mock` uses policy JSON and text clauses from `mcp_server/mock_data`;
embeddings and coverage evaluation still call the configured model provider.
Use its `POL-CASCO-*` policies for that demo. These fixtures differ from the
PDF/claims dataset and the backend's `POL001`-`POL006`. `DATA_MODE=live` cannot complete
terms retrieval until the missing terms-search integration is implemented.

## Initial backend contracts

| Route | Implemented contract |
| --- | --- |
| `GET /health` | Database readiness; 200 ready, 503 unavailable |
| `GET /policies/{policy_id}` | Policy metadata; 404 if absent |
| `POST /policies/{policy_id}/validate` | JSON `incident_date` (ISO date); deterministic existence and inclusive validity-period check |

Swagger: <http://localhost:8001/docs>; schema: <http://localhost:8001/openapi.json>.

```powershell
Invoke-RestMethod http://localhost:8001/health
Invoke-RestMethod http://localhost:8001/policies/POL001
Invoke-RestMethod -Method Post http://localhost:8001/policies/POL001/validate -ContentType application/json -Body '{"incident_date":"2026-11-20"}'
```

Policy read (status is current-date dependent):

```json
{"policy_id":"POL001","status":"active","coverage_type":"CASCO","valid_from":"2026-01-01","valid_to":"2026-12-31","deductible_eur":250.0}
```

Validation:

```json
{"policy_id":"POL001","incident_date":"2026-11-20","exists":true,"policy_active":true,"reason":"valid"}
```

Using `POL006` instead returns `exists:true`, `policy_active:false`, `reason:"expired"`;
using `UNKNOWN` returns `exists:false`, `policy_active:false`, `reason:"policy_not_found"`.
Health returns `{"status":"ok","database":"connected"}` only after a DB round trip.

Validation returns `policy_id`, `incident_date`, `exists`, `policy_active` and
`reason` (`valid`, `not_yet_valid`, `expired`, `policy_not_found`). A missing policy
is a completed negative check (200), while a missing metadata lookup is 404.
Malformed dates return 422; database failures return 503. Metadata status is
computed for the server's current date (`active`, `expired`, `not_yet_active`).
Validation instead uses the incident date, including both validity boundaries;
it can accept historical incidents for policies that have expired today.

Seed identifiers must match the current dataset: `POL001`–`POL005` active on
`2026-11-20`; `POL006` expired before that date. Date validation does not determine
coverage/exclusions or authorize payment.

Policy reads return `policy_id`, lowercase `status`, uppercase
`coverage_type`, `valid_from`, `valid_to`, and `deductible_eur`, without `found`:
the MCP adapter adds `found` itself.

## Known limitations

- Claims and documents endpoints are not implemented.
- Live terms retrieval expects `POST /policies/terms/search`, which is not
  implemented. PDF ingestion and alignment of mock/backend policy fixtures are
  also pending.
- The Intake Agent checks a policy's current status before RAG, so historical
  claims for currently expired policies need additional handling.
- Camunda setup/deployment instructions and the policy/intake flow still need
  verification. Assessment, risk, payout and notification tasks in the full
  TO-BE model remain future work.
- Course LLM Gateway configuration and provider-dependent smoke tests need
  verification. Fifteen integration test cases remain empty placeholders.

## Verification

```powershell
.\.venv\Scripts\python.exe -m pytest -q -ra --ignore=tests/test_smoke.py
.\.venv\Scripts\python.exe -m pip check
```

The offline suite uses dependency overrides and needs no DB or API key. Fifteen
placeholder cases remain skipped. For the separate intake smoke suite, set
`LLM_API_KEY` and working model/embedding settings in `.env`, free port 8000,
then run:

```powershell
.\.venv\Scripts\python.exe -m pytest tests/test_smoke.py -q -ra
```

This suite starts its own MCP server and makes external model/embedding calls.
To check the running Compose stack and its original seeds separately:

```powershell
.\.venv\Scripts\python.exe scripts/verify_api.py
```

The offline skips include three policy cases superseded by the executable API
tests. See [verification.md](docs/verification.md) for the earlier backend test names,
database queries and observed results. Optional diagram
regeneration: `python docs/render_architecture.py` with Pillow installed.
