# Architecture: P30 distributed agent execution

## Components
| Component | Process | Responsibility |
|---|---|---|
| UI | nginx (Compose) or Vite (local) on 127.0.0.1:5230 | Runtime Map, Task Console, Recovery Log, Knowledge Base, API Explorer |
| API | `uvicorn app.main:app` on 8230 (internal in Compose) | Authentication, tenant scoping, submission, read models, metrics |
| Executor | `python -m app.workers.main --role executor` (one per worker identity) | Claims tasks, heartbeats, runs steps, records commits |
| Sweeper | `python -m app.workers.main --role sweeper` | Marks dead workers, reclaims orphaned tasks, records the decision |
| PostgreSQL 16 | `db` in Compose, port 55454 natively | Queue, leases, step rows, ledger, recovery and audit history |

## Task lifecycle
```
queued --claim--> running --step commits--> succeeded
   |                 |  \--transient failure--> queued (backoff, resumes at steps_done)
   |                 |  \--attempts exhausted--> failed
   |                 |  \--deadline / budget--> deadline_exceeded / budget_exhausted
   |                 \--cancel request--> cancel_requested --step boundary--> cancelled
   \--cancel--> cancelled
running (lease lapses or owner dead) --sweeper--> queued | failed | deadline_exceeded
                                              | cancelled | unknown_outcome (never retried)
```
The legal edges are listed in `app/lifecycle.py` and checked before each write.

## One step, end to end
1. The executor runs the step's work (a deterministic sleep in this slice).
2. In one transaction, `record_step` fences on the lease, inserts `task_steps` with `ON CONFLICT DO NOTHING`, inserts the ledger effect `<task>:step:<n>` with `ON CONFLICT DO NOTHING`, and advances `steps_done` with `GREATEST`.
3. A replay after a crash finds nothing to insert. The effect exists once.
4. A notify step adds two more writes: a fenced `external_pending = true` before the remote call, and a remote delivery committed independently. Its acknowledgement is the step commit in step 2.

## Recovery decision order
1. Cancel requested: `cancelled`.
2. External call may have happened (`external_pending`): `unknown_outcome`, not retried.
3. Deadline passed: `deadline_exceeded`.
4. Attempts remain: `queued` with backoff. Committed steps are kept, so the task resumes.
5. Otherwise: `failed` with `RETRIES_EXHAUSTED`.

Every decision writes a recovery event, a task event and an audit row in the same transaction.

## Tenant isolation and masking
- Tenant and caller come from the API key. The body cannot set them (extra fields are forbidden).
- Task reads, steps, events, audit and recoveries are filtered by tenant in SQL. A foreign task id returns 404.
- The snapshot exposes queue depth as an aggregate with no identities. Other tenants' tasks and the current task of a worker are masked.
- Recovery events for worker deaths use the `platform` tenant and are visible to every tenant. They contain worker ids only.

## Timing parameters (defaults)
| Setting | Default | Meaning |
|---|---|---|
| `LEASE_SECONDS` | 4 | Lease window; renewals every `HEARTBEAT_SECONDS` (1) |
| `DEAD_AFTER_SECONDS` | 3 | Heartbeat age after which a worker is dead |
| `SWEEP_INTERVAL_SECONDS` | 1 | How often the sweeper runs |
| `BACKOFF_BASE_SECONDS` / `BACKOFF_CAP_SECONDS` | 0.5 / 4 | Retry backoff |

Worst-case detection of a killed worker is about `max(DEAD_AFTER, LEASE)` plus one sweep interval (about 5 s by default).

## Limits of this design
- Throughput is bounded by one PostgreSQL primary. Measured numbers are in eval/results.json and are local-host only.
- Scheduling is priority then age. There is no per-tenant fairness yet (the earlier p09 fairness code is not imported).
- Steps are deterministic simulated work. No model or external API is called.
