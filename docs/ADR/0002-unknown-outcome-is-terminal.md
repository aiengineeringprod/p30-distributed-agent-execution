# ADR 0002: A possible remote effect that loses its acknowledgement is unknown_outcome, never retried

Status: accepted. Date: 2026-12-03.

## Context
A notify step calls a system outside the database. If the worker loses the acknowledgement after the remote call, the runtime cannot tell whether the remote side acted. Retrying could send the action twice. Declaring success could hide a failure.

## Decision
- Before the remote call the worker sets `external_pending = true` (fenced). The remote system stores its own idempotency key (`external_deliveries`).
- The acknowledgement is a separate fenced step commit that clears the flag.
- If the lease lapses while `external_pending` is still true, the sweeper ends the task as `unknown_outcome` (`decide_recovery` in `app/queue/recover.py`). It never requeues that task.
- A cancel request still wins over an unknown outcome, and a deadline is checked after it. The order is in docs/architecture.md.

## Consequences
- Operators see an honest terminal state that needs reconciliation, not a guessed success. The runbook in README.md says what to do with it.
- The runtime cannot resolve the uncertainty alone. Reconciliation against the remote system is deferred (see README.md, limitations).
- The `drop_ack` fault exists so the behaviour is repeatable in tests and in the UI.
