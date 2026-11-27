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

This checkout initially contains the 12-article insurance PDF, ten sample claims
and four pytest files. Ten tests check data; fifteen integration cases are explicitly
skipped placeholders. No backend or running orchestration is present yet.

Planned backend: Python 3.12, FastAPI, Pydantic, Psycopg, Uvicorn, Docker Compose
and PostgreSQL 16 with pgvector. Exact backend versions will be recorded after
installation and verification.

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
README.md                    Team architecture, setup and contracts
```

Inspect this branch independently of other team branches. Backend/Compose setup,
seed commands and runnable API examples will be added in subsequent milestone
commits. Planned host ports are backend **8001**, MCP **8000**, database **5433**
(container PostgreSQL 5432), avoiding the existing local PostgreSQL listener.

## Initial backend contracts

| Route | Contract planned for this milestone |
| --- | --- |
| `GET /health` | Database readiness; 200 ready, 503 unavailable |
| `GET /policies/{policy_id}` | Policy metadata; 404 if absent |
| `POST /policies/{policy_id}/validate` | JSON `incident_date` (ISO date); deterministic existence and inclusive validity-period check |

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
2. Implement and verify policy reads and deterministic date checks with seeded data.
3. Member 1: deploy BPMN/DMN and wire worker calls to backend port 8001.
4. Member 3: reconcile fixtures, connect MCP reads, and implement terms ingestion/search.
5. Member 4: replace skipped integration scaffolds, collect evidence, extend to 30
   cases and assemble the final report. Report claims of completed agent/workflow
   functionality must be checked against the integrated implementation.
