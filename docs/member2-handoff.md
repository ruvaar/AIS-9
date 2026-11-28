# Member 2 milestone handoff

Stefan Krstevski — 27 November 2026. Initial implementation milestone,
not a production release. Repository branch: `feat/member2-backend-milestone`.
No push, shared-branch merge or rebase was performed.

## Deliverables and status

The backend, database foundation, architecture diagram, README and verification
evidence are complete. The revised Word document is prepared and visually checked
at `../../group9AIS.member2-revised.docx`, outside Git. **Applying it to the original
`../../group9AIS.docx` is pending: the user's Word window locks that file.** Do not
replace the original until it is closed and any newly saved edits are checked.

The original backup is `../../group9AIS.backup-20261127-114808.docx`.
No original document content was discarded. If the original changes when Word
saves, recreate the scoped revision from that latest version and make a fresh
backup rather than overwrite the new work.

## File inventory

All repository files below were newly created relative to `f2f95d4`.
The original six tracked data/test files are unchanged.

| Files | Purpose |
| --- | --- |
| [README.md](../README.md) | Overview, architecture, scope, setup, API examples, current status and next steps |
| [architecture.drawio](architecture.drawio), [architecture.svg](architecture.svg), [architecture.png](architecture.png) | Editable complete planned architecture and matching exports |
| [render_architecture.py](render_architecture.py) | Shared diagram layout regeneration; optional Pillow dependency |
| [compose.yaml](../compose.yaml), [Dockerfile](../Dockerfile), [.dockerignore](../.dockerignore) | Local PostgreSQL/backend containers and build context |
| [.env.example](../.env.example), [.gitignore](../.gitignore) | Synthetic local defaults; exclude secrets, environments and caches |
| [requirements.txt](../requirements.txt), [pytest.ini](../pytest.ini) | Pinned dependencies and pytest discovery; runtime, worker and test requirements were consolidated during integration |
| [backend/__init__.py](../backend/__init__.py), [main.py](../backend/main.py), [db.py](../backend/db.py) | One FastAPI app, health/readiness, DB error handling and Psycopg dependency |
| [policy/__init__.py](../backend/policy/__init__.py), [models.py](../backend/policy/models.py), [router.py](../backend/policy/router.py) | Policy metadata and deterministic validation |
| [claims/__init__.py](../backend/claims/__init__.py), [documents/__init__.py](../backend/documents/__init__.py), [payment/__init__.py](../backend/payment/__init__.py), [notification/__init__.py](../backend/notification/__init__.py) | Explicit future module placeholders |
| [01_schema.sql](../db/init/01_schema.sql), [02_seed_policies.sql](../db/init/02_seed_policies.sql) | pgvector, five schemas, single policy table and six synthetic policies |
| [test_policy_api.py](../tests/test_policy_api.py) | Sixteen executable focused API cases; original scaffolds preserved |
| [verify_api.py](../scripts/verify_api.py) | Repeatable live HTTP checks against the seeded stack |
| [verification.md](verification.md), [this handoff](member2-handoff.md) | Evidence for report Section 6 and team integration notes |

Outside Git: original Word file, byte-identical backup and revised Word copy.
The local virtual environment and document-rendering scratch files are excluded
from commits. No credentials or API keys were required for the implementation.

## Local commits in implementation order

| Commit | Purpose |
| --- | --- |
| `4e18fd8` — `docs: establish project overview and technical architecture` | Establish team scope, ownership, architecture decisions and initial contracts |
| `5900677` — `docs: add system architecture diagram` | Add editable draw.io plus SVG/PNG and reference them in the README |
| `8a24f5a` — `chore: establish FastAPI and PostgreSQL development environment` | Add Compose, five-schema SQL, dependency pins and modular application foundation |
| `2186684` — `feat: implement initial policy retrieval and validation` | Add policy models/routes, six coherent seeds, health and focused tests |
| `958dd5f` — `docs: document local setup, API contracts and verification results` | Record observed runtime/results and add reusable live checks |

This handoff is recorded in an additional final documentation commit. The Word
document and backup remain outside Git, as requested. Use `git log --oneline` to
inspect the final commit and the five required phase commits sequentially.

## Start and use the backend

From the repository root with Docker Desktop running Linux containers:

```powershell
docker compose config --quiet
docker compose up -d --build
Invoke-RestMethod http://localhost:8001/health
```

Health: `{"status":"ok","database":"connected"}`. The stack was left running.
Swagger: <http://localhost:8001/docs>. PostgreSQL host port: 5433; MCP reserves
8000. See the README for host-Python development and safe SQL reapplication.

```powershell
Invoke-RestMethod http://localhost:8001/policies/POL001
Invoke-RestMethod -Method Post http://localhost:8001/policies/POL001/validate -ContentType application/json -Body '{"incident_date":"2026-11-20"}'
```

Metadata on the verification date:

```json
{"policy_id":"POL001","status":"active","coverage_type":"CASCO","valid_from":"2026-01-01","valid_to":"2026-12-31","deductible_eur":250.0}
```

Validation:

```json
{"policy_id":"POL001","incident_date":"2026-11-20","exists":true,"policy_active":true,"reason":"valid"}
```

For the same incident date, `POL006` returns `exists:true`, `policy_active:false`
and `reason:"expired"`; `UNKNOWN` returns `exists:false`, `policy_active:false`
and `reason:"policy_not_found"`. Validation returns 200 for negative business
results; metadata absence is 404; invalid dates are 422; DB failures are 503.
Policy GET status is a current-date snapshot; validation uses inclusive incident
dates, so a historically active policy can pass even if expired today.

## Verification evidence

- Docker Compose configuration/build/start succeeded. Real host/container DB
  connectivity, PostgreSQL 16.16, pgvector 0.8.7, all five schemas and all six
  policy records were verified.
- Full pytest: **26 passed, 15 skipped, 1 upstream deprecation warning**. The
  sixteen new policy tests pass; ten original data tests pass. The fifteen
  original empty scaffolds remain skipped, including three old policy cases.
- Live smoke script: **26 HTTP checks passed**, including all ten current sample
  claims, inclusive dates, historical incidents, missing policies, invalid input,
  Swagger and OpenAPI. Three separate real connection-refusal checks returned
  503 without private details. `pip check` and backend compilation passed.
- Exact commands, test names, version evidence and report-ready Section 6 text
  are in [verification.md](verification.md). No Camunda run, STP rate, RAG accuracy,
  model availability, OCR accuracy or end-to-end timing is claimed.

## Word changes and preservation

The revised copy changes only Section 1, Figure 3, Section 4.1 and Section 4.2.
It corrects Stefan's name, preserves Rudi Val Arčon and Nik Kosednar, explicitly
leaves Member 1's name to be confirmed, and keeps 29 November as the deadline.
Figure 3 uses the actual diagram at 6.45 × 8.256 inches with its caption on the
same page. The architecture text explains practical trade-offs; the stack table
distinguishes observed backend versions from planned integration.

ZIP CRC/XML checks pass. Only `word/document.xml` and `word/media/image3.png`
change; 23 other ZIP parts are byte-identical. All 117 unassigned body nodes,
including other members' sections, tables, figures and the draft appendix, are
canonical-XML identical. LibreOffice scratch rendering was visually inspected:
12 pages versus 10 originally; Figure 3/caption on page 5 and all architecture
choices/technology table on page 6 fit without clipping. Word pagination may
differ. No final submission PDF was exported.

Backup SHA256: `9ad4832ff26c2f9084e18ff014647383facdda5d7f09a1fcee6c771d6fee1a8b`.
Revised-copy SHA256: `eabd52d93d8d47f8de106fd53f5c6f4b52dcd024e0c386ca856a448fc31fabc6`.

## Remaining work and team contracts

- **Member 1:** invoke `POST /policies/{policy_id}/validate` with trusted structured
  incident dates before agents. Camunda owns process state/order and retries;
  LangGraph handles agent execution only. Payment/notification routes and BPMN/DMN
  worker integration are future work.
- **Member 3:** policy GET matches the inspected cached adapter: six fields,
  lowercase status, uppercase coverage and no `found` key. Host MCP should use
  `BACKEND_BASE_URL=http://localhost:8001`. Full live mode still needs terms search:
  `POST /policies/terms/search` is not implemented. Reconcile cached `POL-CASCO-*`
  policies/six mock articles with our `POL001`–`POL006`/twelve-article dataset, and
  fix the agent's current-status gate for historical claims. The two agreed Intake
  tools are `get_policy_details(policy_id)` and
  `search_policy_terms(query, coverage_type, top_k=4)`. No agents were merged or run.
- **Member 4:** use the verification report's suggested Section 6 wording; update
  stale status claims in Sections 3/4.3/6 during final assembly. Those sections
  were preserved to respect ownership. Confirm Member 1's name, finish integration
  scaffolds, expand the dataset and perform final document cleanup/PDF export.
- Production authorization, cancellation/suspension handling, claims/document
  operations, embeddings/RAG, OCR, risk analysis, UI and simulated payments/emails
  remain outside this slice. Read-only MCP annotations and logical schemas do not
  enforce authorization. There is no Kafka, Kubernetes or service split.
