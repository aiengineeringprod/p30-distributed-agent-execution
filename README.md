# P30 | Distributed Agent Execution

Run it with Docker Compose (primary path):

```bash
cp .env.example .env            # then set four random secrets: openssl rand -hex 32
docker compose up --build -d
open http://127.0.0.1:5230      # sign in with the P30_OPERATOR_KEY value from .env
```

Compose starts PostgreSQL 16, the API (internal), two executor workers, one sweeper and the UI on `127.0.0.1:5230`. Check readiness with `docker compose exec api python -c "import urllib.request; print(urllib.request.urlopen('http://localhost:8000/health/ready').read())"`.

> **Status:** the Compose path is written but was **not run** in this environment because the Docker engine did not respond (`docker info` exit 1). The same services were run natively, as described in "Local run without Docker". See docs/verification.md.

## What it shows
A PostgreSQL-backed queue shared by several worker processes. Tasks are claimed with `FOR UPDATE SKIP LOCKED`, held under leases, renewed by heartbeats, and committed one step at a time in fenced transactions. A sweeper recovers work from dead workers, retries transient failures, and records an `unknown_outcome` when a remote side effect may have happened, instead of guessing. The UI animates the worker ring, queue depth, in-flight tasks and recovery events.

## Screenshots
| Runtime Map (busy workers, queue, recovery) | Recovery Log |
|---|---|
| ![Runtime Map](docs/screenshots/runtime-map.png) | ![Recovery Log](docs/screenshots/recovery-log.png) |

| Task Console | Check My Understanding |
|---|---|
| ![Task Console](docs/screenshots/task-console.png) | ![Quiz](docs/screenshots/understanding.png) |

| Knowledge Base | API Explorer |
|---|---|
| ![Knowledge base](docs/screenshots/knowledge-base.png) | ![API Explorer](docs/screenshots/api-explorer.png) |

More: [Code Explained](docs/screenshots/code-explained.png), [Tools & Frameworks](docs/screenshots/tools-frameworks.png), [Term Glossary](docs/screenshots/glossary.png), [mobile layout](docs/screenshots/mobile.png).

## Endpoints
- UI: http://127.0.0.1:5230 (Knowledge Base, Runtime Map, Task Console, Recovery Log, Check My Understanding)
- API docs (Compose: through the UI proxy): http://127.0.0.1:5230/docs and http://127.0.0.1:5230/openapi.json
- Health: `/health/live`, `/health/ready`; metrics: `/metrics` (Prometheus text)
- Versioned contract: `p30.v1`. The exported spec is in `api/openapi.json`.

## Authentication and tenancy
Every operation except health and metrics needs `X-API-Key`. Keys map to a tenant, caller and role through `AUTH_KEYS`. Operators submit and cancel. Viewers only read. Tenant identity is never taken from the request body. A foreign task id returns 404.

Submissions need `Idempotency-Key`. A replay with the same body returns the original task (200). The same key with a different body returns 409.

## Local run without Docker
This is how the stack was verified here (PostgreSQL 17 on port 55454):

```bash
# 1. Database and schema
psql "postgresql://USER@127.0.0.1:55454/p30" -f deploy/init.sql
# 2. Backend (Python 3.11+); load .env, then export DATABASE_URL and AUTH_KEYS (see compose.yaml for the JSON)
cd backend && python -m venv .venv && . .venv/bin/activate && pip install -e ".[test]"
uvicorn app.main:app --host 127.0.0.1 --port 8230
# 3. Workers (one command per worker identity)
WORKER_ID=worker-a python -m app.workers.main --role executor
WORKER_ID=worker-b python -m app.workers.main --role executor
WORKER_ID=sweeper-1 python -m app.workers.main --role sweeper
# 4. UI (Vite proxies /api to 8230)
cd frontend && npm ci && P30_API_URL=http://127.0.0.1:8230 node node_modules/vite/bin/vite.js
```

## Tests
```bash
# Backend: unit, PostgreSQL integration, adversarial and the OS-level SIGKILL test
cd backend && TEST_DATABASE_URL=postgresql+asyncpg://USER:PASS@127.0.0.1:55454/p30_test python -m pytest -q
# Frontend
cd frontend && node node_modules/typescript/bin/tsc --noEmit && node node_modules/vitest/vitest.mjs run && npm run build
# End to end and screenshots (stack must be running)
P30_OPERATOR_KEY=... node node_modules/@playwright/test/cli.js test
# Scenario replay and load
P30_OPERATOR_KEY=... python eval/bench.py --tasks 30
```
The worker-kill test (`backend/tests/integration/test_worker_kill.py`) starts real worker processes, sends SIGKILL to the one holding a task mid-way, and checks the task completes once. Its steps are committed exactly once. Without `TEST_DATABASE_URL`, database and kill tests are skipped.

Compose test profile: `docker compose --profile test run --rm tests` runs the backend suite against a tmpfs PostgreSQL. This was not run here.

## Security
- Least privilege: deny by default. Roles are checked at the final enforcement point (`app/policy.py`). Unknown roles and job types are refused.
- Keys are compared in constant time. Keys shorter than 32 characters are refused at startup.
- Input is validated by strict Pydantic models. Unknown fields are rejected. Error messages name fields but never echo payloads.
- Logs carry identifiers and states, not payloads or keys. The Code Explained tab serves only an allowlist of modules, never configuration.
- The `.env` file holds local secrets and is git-ignored. Only `.env.example` is committed.
- The threat model and residual risks are in security/threat-model.md.

## Troubleshooting
- **`AUTH_KEYS must define at least one principal`**: the API started without keys. Set `AUTH_KEYS` (Compose builds it from `.env`).
- **Tasks stay `queued`**: no worker is running. Start an executor, then check the Runtime Map.
- **Workers show `dead` after a slow step**: a heartbeat was delayed longer than `DEAD_AFTER_SECONDS`. Raise it, or check database load. The worker's later writes are fenced and fail safely.
- **`unknown_outcome`**: a notify step may have reached the remote system but its acknowledgement was lost. Reconcile with the remote system by its idempotency key (the `external_deliveries` table). Do not resubmit the task.
- **422 `BUDGET_INSUFFICIENT`**: the plan has more steps than budget units. Raise `budget_units` or reduce `steps`.
- **409 `IDEMPOTENCY_CONFLICT`**: the key was reused with a different body. Use a new key.
- **UI shows no data**: check that the API answers `/health/ready` and that `P30_API_URL` points at it.

## Limitations and deferred production controls
- Compose was not run here. Azure was not reached, and the Bicep template is not deployed or validated (deploy/azure/README.md).
- Scheduling is priority then age. Tenant fairness is not implemented.
- Steps are deterministic simulated work. No model is called and no real external system is contacted.
- Unknown outcomes are not reconciled automatically. An operator must act on them.
- No rate limiting, key rotation, mTLS, or per-tenant quotas. Those belong in the gateway for production.
- Throughput depends on a single PostgreSQL primary. The load numbers are local only.
- OpenTelemetry spans are emitted but not shipped to a collector in this slice (set `OTEL_EXPORTER_OTLP_ENDPOINT` to enable export).

## Layout
`backend/app/queue/` (one file per queue operation), `backend/app/workers/` (executor and sweeper roles), `backend/app/jobs/pipeline.py` (the job), `backend/tests/` (unit, integration, adversarial, kill), `frontend/src/` (UI), `deploy/init.sql` (schema), `docs/` (architecture, verification, ADRs), `security/`, `observability/`, `eval/`, `fixtures/`, `api/openapi.json`.

<!-- COMPOSE_CI:START -->
## Portable Compose CI

The [Compose CI workflow](.github/workflows/compose-ci.yml) runs on pull requests,
pushes to `main`/`master`, and manual dispatch. It builds images, executes backend
and frontend tests, starts a fresh fixture stack, and checks readiness, OpenAPI
and Swagger through the UI proxy.
Browser scenarios are not part of this project's baseline CI gate.

Run the same checks from this project directory:

```bash
python3 .github/scripts/compose_ci.py --project-id p30
```

CI generates temporary credentials from `.env.example`; it does not read or
overwrite your `.env`. It removes only its own temporary Compose stack and volumes.
Safe summaries, redacted logs and available browser screenshots are written to
`ci-artifacts/` (git-ignored). No Azure credentials or paid model calls are required.

Workflow presence/configuration validation is not a hosted CI success claim,
live Azure verification or production certification.
<!-- COMPOSE_CI:END -->
