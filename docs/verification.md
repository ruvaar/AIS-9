# Member 2 milestone verification — 27 November 2026

Implementation baseline: commit `2186684`; dedicated branch
`feat/member2-backend-milestone`, based on Member 4's `f2f95d4`.
No shared branch merge, rebase or push was performed. Existing data/tests were
preserved. See [README](../README.md) for setup and API examples.

## Executed checks

| Command / check | Observed result |
| --- | --- |
| `docker compose config --quiet` | Exit 0; Compose v2.32.4-desktop.1 |
| `docker compose up -d --build` | Exit 0; database healthy, Uvicorn startup complete |
| `docker compose ps` | Database published on loopback 5433; backend on loopback 8001 |
| Host Psycopg connection using the backend DB dependency | Connected to database `ais`; real PostgreSQL version query succeeded |
| SQL server / extension queries | PostgreSQL 16.16; `vector` 0.8.7 |
| Schema / table inspection | `policy`, `claims`, `documents`, `payment`, `notification`; only `policy.policies` has a module table |
| Seed inspection | Six rows `POL001`–`POL006`; all CASCO, five 2026 validity periods and one 2025 period |
| `python scripts/verify_api.py` using the host venv | Exit 0: `PASS: 26 live HTTP checks; 10 sample claims match policy_active ground truth.` |
| Browser inspection of `/docs` | Swagger loaded and displayed policy GET/POST validation plus health; response models present |
| Real DB connection refusal | A separate TestClient process pointed `DATABASE_URL` at unused loopback port 1; health/read/validate each returned 503 with only `Database unavailable` |
| `python -m pytest tests/test_policy_api.py -q` | Exit 0: 16 passed |
| `python -m pytest -q -ra` | Exit 0: 26 passed, 15 skipped, 1 warning |
| `python -m pip check` | Exit 0: no broken requirements |
| `python -m compileall -q backend` | Exit 0 |
| Diagram validation | draw.io/SVG XML parsed; PNG and Edge-rendered SVG visually checked |

The venv command prefix on Windows is `.\.venv\Scripts\python.exe`.
Docker Desktop was initially stopped; starting it succeeded. The stack remains
running for demonstration. No unrelated local PostgreSQL instance was modified.

Database checks can be repeated with:

```powershell
docker compose exec -T db psql -U ais -d ais -c "SELECT version(); SELECT extname, extversion FROM pg_extension WHERE extname='vector';"
docker compose exec -T db psql -U ais -d ais -c "SELECT schema_name FROM information_schema.schemata WHERE schema_name IN ('policy','claims','documents','payment','notification') ORDER BY schema_name;"
docker compose exec -T db psql -U ais -d ais -c "SELECT * FROM policy.policies ORDER BY policy_id;"
```

## Behavioral evidence

New tests in [test_policy_api.py](../tests/test_policy_api.py) use the real FastAPI
routes and override only the database dependency. The live smoke script then
checks the same HTTP surface against real PostgreSQL persistence.

| Requirement | Evidence |
| --- | --- |
| Metadata fits Member 3 adapter, without a duplicate `found` key | `test_get_policy_matches_mcp_contract`; live POL001 exact response |
| Active incident / inclusive start and end / outside period | `test_validation_uses_inclusive_incident_dates` (5 named cases); live boundary checks |
| Expired policy and valid historical incident | `test_expired_policy_is_checked_at_incident_date` (2 cases); live POL006 checks |
| Missing policy is GET 404 and validation 200 negative | `test_nonexistent_policy_returns_lookup_404_and_negative_validation`; live UNKNOWN checks |
| Missing, malformed and impossible incident dates | `test_invalid_incident_date_returns_422` (3 cases); live 422 checks |
| Database errors do not fabricate data or expose details | `test_database_failure_returns_503_without_details` (3 routes); actual refused-connection checks |
| Policy identifiers remain SQL parameters | `test_policy_identifier_is_a_query_parameter`; live SQL-like unknown identifier gets 404 |
| Current team's ten sample expectations match | Live script loads the unchanged JSON and checks every `policy_active` result; independent SQL comparison also passed |
| Health, Swagger and OpenAPI work | Live health exact response; `/docs` loaded in browser; script asserts all 3 OpenAPI paths and policy/validation schemas |

All ten original data consistency tests pass. Fifteen unchanged placeholders skip:
9 Intake/RAG, 3 MCP boundary cases, and 3 original policy cases with empty bodies.
The new policy test file supplies working coverage without rewriting Member 4's
scaffolding. The sole warning is an upstream Starlette TestClient reference to
AnyIO's deprecated `BlockingPortal` alias; no application failure occurred.

## Versions actually observed

Host Python 3.12.0; container Python 3.12.16; FastAPI 0.115.12; Pydantic 2.11.4;
Psycopg/psycopg-binary 3.2.9; Uvicorn 0.34.2; python-dotenv 1.1.0;
pytest 8.3.5; HTTPX 0.28.1. The backend container independently reported the same
runtime package pins. Docker Engine 27.5.1; PostgreSQL 16.16; pgvector 0.8.7.
Base image tags track patch releases; these versions describe this execution.

## Integration handoff and limits

- **Member 1:** Camunda owns routing and job execution. Call validation with trusted
  `policy_id` and structured `incident_date` before agent work. HTTP 200 with
  `policy_active=false` is a business result; 503 is a retryable infrastructure
  error. Payment and notification routes are not implemented. No workflow/DMN
  execution or process timing/STP result was measured here.
- **Member 3:** host backend URL is `http://localhost:8001`. GET returns raw policy
  metadata and 404 for absence; MCP adds `found`. The cached adapter at
  `origin/feat/mcp-intake` (`136a51b`) was inspected, not merged or executed. Its
  policy IDs and six-article mock terms differ from `POL001`–`POL006` and our
  twelve-article PDF. Its current-status gate also needs historical-claim handling.
  `POST /policies/terms/search` remains unimplemented (normal 404); its proposed
  body is `{query, coverage_type, top_k}` and response is
  `{matches:[{article, clause_id, text, score}]}`. No RAG pipeline, embedding table
  or 768-dimension runtime check is claimed. Reported Gemini model names and
  cached branch package declarations are unverified as running dependencies.
- **Security:** schemas are logical organization, not enforced isolation.
  Read-only MCP annotations are metadata. Service authorization, credentials for
  separate roles and network enforcement remain outside this local milestone.
- **Domain scope:** validity dates and existence only; cancellation, suspension,
  fraud decisions, cost extraction, claims/document CRUD and real transactions
  remain future work. GET status uses today's server date; validation uses the
  incident date and makes no coverage/exclusion or payment decision.

## Suggested Section 6 text for Member 4

Member 2 implemented a FastAPI policy slice backed by PostgreSQL 16 with pgvector
enabled and five logical schemas. Six synthetic policies support all ten sample
claims. Docker Compose build/start, database connectivity and Swagger were
verified locally. The full pytest run produced 26 passes and 15 unchanged skipped
scaffolds; 26 live HTTP checks passed, including active, expired, nonexistent and
boundary-date policy scenarios. Database connection failures returned HTTP 503.
This evidence verifies the backend policy slice, not an integrated Camunda,
agent/RAG workflow or end-to-end claim-processing performance.
