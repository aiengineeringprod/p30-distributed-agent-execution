# ADR 0001: SKIP LOCKED claims, leases and fenced writes in PostgreSQL

Status: accepted. Date: 2026-12-03.

## Context
Several worker processes must share one queue. A worker can be slow, paused or killed at any point. Work must neither run twice in a way that duplicates effects nor be lost when a worker disappears.

## Decision
- Claims use `SELECT ... FOR UPDATE SKIP LOCKED` inside a single `UPDATE`, so the claim and the lease start in one write (`app/queue/claim.py`).
- A lease is `lease_owner` plus `lease_expires_at`. Heartbeats renew it three times per window (`app/queue/heartbeat.py`).
- Every write that changes a running task is fenced on `lease_owner` and an active status. A stale owner matches zero rows (`record_step.py`, `complete.py`, `requeue.py`).
- Recovery is a separate process (`app/workers/sweeper.py`) that reclaims with `SKIP LOCKED`, so two sweepers never handle the same orphan.

## Alternatives considered
- A message broker (RabbitMQ, SQS) with visibility timeouts. It gives delivery, but exactly-once effects still need a ledger in the database. We keep one system of record for the MVP.
- Advisory locks per task. They release with the session, which is a poor fit for a worker that is killed. Leases stored in rows survive the process.
- Leader election for the queue. Not needed: claims are already safe under concurrency.

## Consequences
- The database is the throughput limit. The design is honest about that; see docs/architecture.md.
- Recovery latency is bounded below by the lease window and the dead-after window (defaults 4 s and 3 s).
- Any new write to a running task must carry the same fence, or the design silently breaks. The unit and kill tests are the guard.
