# Verification

## Current fixture container release (2026-12-06)

The isolated Compose runner passed configuration, image builds, service readiness,
HTTP/OpenAPI/Swagger smoke checks, **92 backend, 26 frontend and 6 browser tests**,
with no skipped tests and successful owned-stack cleanup. The standalone runner
explicitly starts both executors and the sweeper. A browser test submits its own
two-step task with one transient failure, requires the actual task to reach
`succeeded`, checks progress 2/2, exactly two committed steps, and attempt-two trace
evidence. Ten working captures are refreshed in `docs/screenshots/` and linked
from the README; knowledge/API pages, seven-question grading and mobile layout
are checked.

Evidence: [`results.json`](../../../quality/ci-checks/p30-browser-release/results.json).
The initial failed browser assertion and redacted logs are retained; the published
task lifecycle uses `succeeded`, not `completed`. Repeat from the project root:

```bash
python3 .github/scripts/compose_ci.py --project-id p30 --browser
```

This is source-fingerprinted, fixture-only worktree evidence using temporary
credentials and databases. It is not clean-checkout reproduction, hosted Actions,
live Azure deployment, multi-host capacity, collector delivery or independent
acceptance. Existing databases were preserved.

## Historical native verification

Status date: 2026-12-03. Read this with the "Not verified" list at the end.

## Commands and results
| Check | Command (from the stated folder) | Result |
|---|---|---|
| Backend tests (unit, PostgreSQL integration, adversarial, OS-level kill) | `TEST_DATABASE_URL=... python -m pytest -q` in `backend/` (Python 3.14 venv, PostgreSQL 17 on 55454) | **92 passed, 0 failed** (unit 56, db/API/adversarial 35, kill 1) |
| Backend lint | `ruff check app tests` | clean after one import-order fix |
| Frontend typecheck | `node node_modules/typescript/bin/tsc --noEmit` in a colon-free mirror | pass |
| Frontend unit tests | `node node_modules/vitest/vitest.mjs run` in the mirror | **26 passed, 0 failed** across 5 files |
| Frontend build | `npm run build` in the mirror | pass |
| End-to-end and screenshots | `P30_OPERATOR_KEY=... node node_modules/@playwright/test/cli.js test` against the live stack | **5 passed, 0 failed**; 10 screenshots written |
| Live API smoke | scripted submission, replay, conflict, transient retry, notify, dropped acknowledgement, live SIGKILL | all behaved as specified (see below) |
| Scenario replay and load | `python eval/bench.py --tasks 30` | 6/6 scenarios passed; 30/30 load tasks succeeded |
| OpenAPI export | `curl /openapi.json` into `api/openapi.json` | 16 paths, title `P30 | Distributed Agent Execution` |

The mirror exists because the workspace path contains a colon, which breaks Vitest's jsdom suites and some Vite tooling. Source was copied to a colon-free folder for those three commands. Backend tests run from the real path.

Performance (eval/results.json): 30 tasks submitted at once, each two 50 ms steps, two executors on one host. Latency is submit-to-terminal as seen by the client: p50 1041.6 ms, p95 1749.5 ms, p99 1757.2 ms. Wall clock 1.91 s, 15.7 tasks/s. Local numbers only, and they include a 0.1 s poll interval.

## Live fault evidence (native stack)
- **SIGKILL mid-task:** `worker-a` was killed with SIGKILL after committing steps 0 and 1 of a 6-step task. The sweeper recorded `worker.dead` and `task.recovered` (reason `lease_expired`). `worker-b` resumed at step 2 (`resumed_from_step: 2`). The ledger holds 6 compute effects and 1 completion effect.
- **Dropped acknowledgement:** a notify step with `drop_ack` ended as `unknown_outcome` after the lease lapsed, with no retry.
- **Transient failure:** the first attempt failed, the task was requeued with backoff, and the second attempt succeeded.

## Acceptance criteria (PRD section 12)
| Criterion | Evidence | Status |
|---|---|---|
| Setup and execution from a clean checkout with documented commands | README native path run end to end; Compose path written but not run (Docker unresponsive) | Partly verified. Native yes, Compose no |
| API contracts and configuration are versioned | `CONTRACT_VERSION = "p30.v1"`; `test_openapi_operations_have_summaries_and_tags`; contract unit tests | Verified |
| At least 10 positive, negative and boundary tests | 14 boundary cases (`test_bounds_are_enforced_at_both_edges` and `test_bounds_accept_their_limits`, seven each), plus `test_replay_with_same_key...`, `test_same_key_with_changed_body_returns_409`, `test_budget_below_the_step_count...`, `test_missing_idempotency_key_is_rejected`, `test_budget_boundary_is_exact` | Verified (92 tests in total) |
| Authorization and tenant isolation tests pass | `test_viewer_cannot_submit_or_cancel`, `test_cross_tenant_read_and_cancel_are_not_found`, `test_snapshot_masks_other_tenants...`, `test_other_tenants_cannot_see_or_cancel_a_task`, `test_audit_records...`, adversarial `test_viewer_privilege_probe...` | Verified |
| Timeout, retry and unknown-outcome behaviour demonstrated | `test_dead_worker_task_is_requeued_and_resumes...`, `test_unknown_outcome_is_recorded_and_never_retried`, `test_deadline_passed_during_recovery_ends_the_task`, `test_sigkill_mid_task_recovers_and_completes_exactly_once`, scenarios `transient-retry`, `retries-exhausted`, `dropped-ack-unknown-outcome` | Verified |
| Traces and operational metrics are queryable | `/api/v1/tasks/{id}/events`, `/api/v1/tasks/{id}/steps`, `/metrics` (`test_metrics_endpoint...`), `/api/v1/runtime/metrics`, observability/queries.md | Verified for local reads. OTLP export not verified (no collector) |
| README covers architecture, local run, tests, security, troubleshooting | README.md, docs/architecture.md, security/threat-model.md | Verified by review |
| Known limitations and deferred controls documented | README.md "Limitations", docs/architecture.md "Limits of this design" | Verified by review |

## Test-to-requirement map (functional requirements, PRD section 5)
1. Validated request with tenant, caller, purpose and correlation: `TaskCreate` and `Principal` contract tests; `test_tenant_in_the_body_is_rejected...`.
2. Explicit, versioned execution: `lifecycle` edge tests and `CONTRACT_VERSION`.
3. Validate all proposals: `test_malformed_idempotency_keys_are_rejected`, `test_unknown_job_type_is_not_submittable`.
4. Deadlines, budgets, retries, cancellation: `test_deadline_passed...`, `test_budget_boundary_is_exact`, `test_backoff_doubles...`, `test_queued_cancel_is_immediate...`.
5. Persist idempotency, recovery and audit state: `test_replayed_step_writes_its_ledger_effect_exactly_once`, `test_finish_writes_one_completion_effect...`, audit test.
6. Structured result with status, evidence and error codes: `result` and `error_code` fields; taxonomy endpoint.
7. Health, readiness and metrics: `/health/live`, `/health/ready`, `/metrics`.
8. Deterministic fixtures and replays: fixtures/scenarios.json replayed by eval/bench.py.

## Not verified
- **Docker Compose was not run.** `timeout 15 docker info` returned exit code 1, so the engine was treated as unresponsive and not restarted. `docker compose config`, `docker compose up --build -d` and the containerised `/health/ready` check were not run. The compose.yaml and Dockerfiles were written but not built.
- **Live Azure was not verified.** Azure is not reachable here. deploy/azure/main.bicep was not compiled or deployed. No Azure OpenAI call is made, because this PRD's runtime uses no model.
- The screenshots and the live fault run use the native processes, not containers.
- The backend was tested on Python 3.14 locally. The Dockerfile targets Python 3.11, which was not exercised.
- Vitest, tsc and the build ran from a colon-free mirror, not from the workspace path.
- Load testing covered one host, 30 tasks and two executors. No sustained, multi-host or saturation test was run. Results are not a capacity claim.
- OpenTelemetry spans are emitted through the API but were not exported to a collector.
- Reconciliation of unknown outcomes with the remote system is not implemented; such tasks need an operator.
- No threat model review by a security team; security/threat-model.md is the project's own analysis.
