"""Recovery of work from dead workers. Two operations: mark workers whose heartbeat went stale as
dead, and reclaim the tasks they held. Reclaim is decided by a pure function so the policy can be
tested without a database. The reclaim lock uses SKIP LOCKED, so two sweepers never double-recover.
"""

from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from ..errors import TASK_ERROR_CODES
from ..lifecycle import assert_transition
from ..policy import retry_backoff_seconds
from ..telemetry import traced
from .events import add_audit, add_recovery_event, add_task_event

PLATFORM_TENANT = "platform"


def decide_recovery(
    status: str,
    external_pending: bool,
    deadline_passed: bool,
    attempt: int,
    max_attempts: int,
) -> tuple[str, str, str]:
    """Pure decision for an orphaned task. Returns (next_status, error_code, recovery_kind).

    Order matters: a cancel wins; a remote call that may have happened is never retried; an
    expired deadline ends the task; otherwise the task is retried while attempts remain.
    """
    if status == "cancel_requested":
        return "cancelled", "CANCELLED", "task.cancelled_on_recovery"
    if external_pending:
        return "unknown_outcome", "UNKNOWN_OUTCOME", "task.unknown_outcome"
    if deadline_passed:
        return "deadline_exceeded", "DEADLINE_EXCEEDED", "task.deadline"
    if attempt < max_attempts:
        return "queued", "LEASE_EXPIRED", "task.recovered"
    return "failed", "RETRIES_EXHAUSTED", "task.failed_on_recovery"


async def mark_dead_workers(engine: AsyncEngine, dead_after_seconds: float) -> list[dict[str, Any]]:
    """Mark workers with a stale heartbeat as dead. Returns the workers newly marked."""
    with traced("recovery.mark_dead_workers"):
        async with engine.begin() as conn:
            rows = (
                await conn.execute(
                    text("""
                    UPDATE workers SET state = 'dead'
                    WHERE state IN ('idle', 'busy')
                      AND heartbeat_at < now() - make_interval(secs => :dead)
                    RETURNING worker_id, role, current_task_id::text AS task_id, current_tenant AS tenant_id"""),
                    {"dead": dead_after_seconds},
                )
            ).all()
            dead = [dict(row._mapping) for row in rows]
            for worker in dead:
                await add_recovery_event(conn, PLATFORM_TENANT, None, worker["worker_id"], "worker.dead", "dead",
                                         {"held_task": worker["task_id"], "role": worker["role"]})
            return dead


async def reclaim_orphans(
    engine: AsyncEngine,
    *,
    backoff_base: float,
    backoff_cap: float,
    limit: int = 20,
) -> list[dict[str, Any]]:
    """Reclaim tasks whose lease expired or whose owner is dead. Returns one record per task."""
    reclaimed: list[dict[str, Any]] = []
    with traced("recovery.reclaim") as span:
        async with engine.begin() as conn:
            rows = (
                await conn.execute(
                    text("""
                    SELECT t.id::text AS id, t.tenant_id, t.status, t.attempt, t.max_attempts,
                      t.external_pending, t.steps_done, t.steps_total, t.lease_owner, t.correlation_id,
                      t.deadline_at < now() AS deadline_passed,
                      (t.lease_expires_at < now()) AS lease_expired,
                      (w.worker_id IS NULL OR w.state = 'dead') AS owner_dead
                    FROM tasks t LEFT JOIN workers w ON w.worker_id = t.lease_owner
                    WHERE t.status IN ('running', 'cancel_requested')
                      AND (t.lease_expires_at < now() OR w.worker_id IS NULL OR w.state = 'dead')
                    ORDER BY t.lease_expires_at NULLS FIRST
                    LIMIT :limit
                    FOR UPDATE OF t SKIP LOCKED"""),
                    {"limit": limit},
                )
            ).all()
            for raw in rows:
                row = dict(raw._mapping)
                next_status, code, kind = decide_recovery(
                    row["status"], row["external_pending"], row["deadline_passed"],
                    row["attempt"], row["max_attempts"],
                )
                assert_transition(row["status"], next_status)
                backoff = retry_backoff_seconds(row["attempt"], backoff_base, backoff_cap)
                await conn.execute(
                    text("""
                    UPDATE tasks SET status = :status, error_code = :code, error_category = :category,
                      lease_owner = NULL, lease_expires_at = NULL, external_pending = false,
                      available_at = CASE WHEN :status = 'queued'
                        THEN now() + make_interval(secs => :backoff) ELSE available_at END,
                      finished_at = CASE WHEN :status = 'queued' THEN NULL ELSE now() END,
                      updated_at = now()
                    WHERE id = CAST(:id AS uuid)"""),
                    {"status": next_status, "code": code, "category": TASK_ERROR_CODES[code],
                     "backoff": backoff, "id": row["id"]},
                )
                reason = "lease_expired" if row["lease_expired"] else "owner_dead"
                if row["owner_dead"] and row["lease_owner"]:
                    await conn.execute(
                        text("UPDATE workers SET recovered_count = recovered_count + 1 WHERE worker_id = :w"),
                        {"w": row["lease_owner"]},
                    )
                detail = {
                    "from_worker": row["lease_owner"],
                    "reason": reason,
                    "previous_status": row["status"],
                    "attempt": row["attempt"],
                    "steps_done": row["steps_done"],
                    "steps_total": row["steps_total"],
                    "external_pending": row["external_pending"],
                }
                await add_recovery_event(conn, row["tenant_id"], row["id"], row["lease_owner"], kind,
                                         next_status, detail)
                await add_task_event(conn, {**row, "attempt": row["attempt"]}, "sweeper", "lease.reclaim",
                                     next_status, 0, detail)
                await add_audit(conn, row["tenant_id"], "system:sweeper", "lease.reclaim",
                                f"task/{row['id']}", next_status, row["correlation_id"])
                reclaimed.append({"task_id": row["id"], "tenant_id": row["tenant_id"],
                                  "outcome": next_status, "kind": kind, **detail})
        span.set_attribute("reclaimed", len(reclaimed))
    return reclaimed
