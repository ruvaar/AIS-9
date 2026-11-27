# AIS Group 9 — Car Insurance Claims

MSc project for Architecture of Information Systems for Digital Transformation,
University of Ljubljana. Type A: agent-assisted business process transformation.
Initial milestone: **29 November 2026**.

Manual claims handling repeats policy checks, policy-term searches and repair
estimate transcription. Our target is a locally runnable demonstration that
automates simple car damage claims and sends uncertain cases to an adjuster.
All policies and claims are synthetic; payments and notifications will be simulated.

## Scope and architecture

![Planned system architecture; highlighted boxes identify the milestone scope](docs/architecture.svg)

[Editable draw.io source](docs/architecture.drawio) · [PNG for reports](docs/architecture.png).
The diagram shows the complete target; highlighted components identify this
milestone's implementation scope, not an end-to-end running system.

The target covers CASCO/liability car damage with a workshop repair-estimate PDF.
It excludes bodily injury, legal disputes, photo-based damage estimation and real
bank/email integrations.

| Component | Responsibility and owner |
| --- | --- |
| Customer form / Camunda Tasklist | Claim submission / human adjuster review; planned |
| Camunda 8, BPMN and DMN | Process state, execution order, job retries, decisions and human tasks; Member 1 |
| Intake / Assessment / Risk agents | Bounded coverage analysis / PDF-OCR extraction / history and fraud indicators; Member 3 |
| Read-only MCP server | Explicit tool allowlist adapting backend reads for agents; Member 3 |
| One FastAPI backend | Five logical modules: policy, claims, documents, payment, notification; Member 2 |
| One PostgreSQL 16 database + pgvector | Five matching logical schemas; persistent business records and planned policy embeddings; Member 2 / Member 3 for RAG |
| Synthetic data and evaluation | Fixtures, integration tests, measured results and final report assembly; Member 4 |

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

This branch implements FastAPI policy retrieval, deterministic incident-date
validation and a database-backed health check. Docker Compose initializes five
PostgreSQL schemas, pgvector and six synthetic policies. Claims, documents,
payment and notification are package/schema placeholders. The original
12-article PDF, ten claims and four test files are preserved; fifteen integration
cases remain explicitly skipped placeholders. Focused API tests pass; live
database and container verification follows in the next milestone phase.

Backend dependencies are pinned in [requirements.txt](requirements.txt) and
[requirements-dev.txt](requirements-dev.txt): Python 3.12, FastAPI, Pydantic,
Psycopg, Uvicorn and pytest. PostgreSQL 16 with pgvector is configured through
Docker Compose. Runtime verification follows after the policy slice.

Member 3's locally cached `origin/feat/mcp-intake` branch contains FastMCP from the
Python MCP SDK, Streamable HTTP on port 8000, LangGraph and Pydantic code. It is
**not merged or verified in this checkout**. The report describes Gemini through
an OpenAI-compatible API, `gemini-embedding-001` with 768 dimensions and Intake tools
`get_policy_details(policy_id)` and
`search_policy_terms(query, coverage_type, top_k=4)`. RAG ingestion, provider/model
availability and end-to-end integration still need Member 3's verification.

## Repository and local setup

```text
data/insurance_terms.pdf      Synthetic terms; Member 4
data/sample_claims.json       Ground truth for ten claims; Member 4
tests/                       Existing data checks and skipped integration scaffolds
backend/                     One FastAPI app with five module packages
db/init/                     New-volume SQL initialization
docs/                        Editable architecture and exports
compose.yaml                 PostgreSQL + backend, persistent database volume
README.md                    Team architecture, setup and contracts
```

Use Docker Desktop with Linux containers and Docker Compose v2. From this
repository, copy `.env.example` to `.env` if changing the local defaults, then:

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
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
docker compose up -d db
.\.venv\Scripts\python.exe -m uvicorn backend.main:app --port 8001 --reload
```

Run either the host backend or Compose backend on port 8001, not both. Linux/macOS
can use `python3.12` and `.venv/bin/python`. SQL in `db/init` runs automatically
only for a new database volume. Preserve existing volumes; there is no need to
delete one to apply additive SQL. Reapply scripts explicitly when needed.

## Initial backend contracts

| Route | Implemented contract |
| --- | --- |
| `GET /health` | Database readiness; 200 ready, 503 unavailable |
| `GET /policies/{policy_id}` | Policy metadata; 404 if absent |
| `POST /policies/{policy_id}/validate` | JSON `incident_date` (ISO date); deterministic existence and inclusive validity-period check |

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

For Member 3, policy reads return `policy_id`, lowercase `status`, uppercase
`coverage_type`, `valid_from`, `valid_to`, and `deductible_eur`, without `found`:
the cached MCP adapter adds `found` itself. Its proposed
`POST /policies/terms/search` contract is reserved for Member 3's RAG integration
and is not part of the policy slice. That branch's `POL-CASCO-*` fixtures and
six-article mock terms differ from this checkout's data and need reconciliation.
There is no agreed executable claims/documents API in the existing tests, so
their modules will remain placeholders rather than fabricated CRUD endpoints.

## Next steps

1. Add the complete planned architecture diagram and minimal backend environment.
2. Verify the completed policy slice and local database with seeded data.
3. Member 1: deploy BPMN/DMN and wire worker calls to backend port 8001.
4. Member 3: reconcile fixtures, connect MCP reads, and implement terms ingestion/search.
5. Member 4: replace skipped integration scaffolds, collect evidence, extend to 30
   cases and assemble the final report. Report claims of completed agent/workflow
   functionality must be checked against the integrated implementation.
