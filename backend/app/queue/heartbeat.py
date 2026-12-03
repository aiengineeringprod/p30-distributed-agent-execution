"""Worker liveness and lease renewal. A heartbeat proves the process is alive; a lease renewal
proves this worker still owns the task. Renewal is fenced on lease_owner, so a worker whose
lease was reclaimed gets zero rows back and must stop."""

from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from ..telemetry import traced


async def register_worker(engine: AsyncEngine, worker_id: str, role: str, host: str, pid: int) -> None:
    async with engine.begin() as conn:
        await conn.execute(
            text("""
            INSERT INTO workers (worker_id, role, host, pid, state, heartbeat_at)
            VALUES (:id, :role, :host, :pid, 'idle', now())
            ON CONFLICT (worker_id) DO UPDATE SET role = :role, host = :host, pid = :pid,
              state = 'idle', current_task_id = NULL, current_tenant = NULL,
              heartbeat_at = now(), started_at = now()"""),
            {"id": worker_id, "role": role, "host": host, "pid": pid},
        )


async def beat(
    engine: AsyncEngine,
    worker_id: str,
    state: str,
    task_id: str | None = None,
    tenant_id: str | None = None,
) -> None:
    """Refresh the worker row. A worker marked dead by the sweeper is revived by its next beat."""
    async with engine.begin() as conn:
        await conn.execute(
            text("""
            UPDATE workers SET state = :state, current_task_id = CAST(:task AS uuid),
              current_tenant = :tenant, heartbeat_at = now()
            WHERE worker_id = :id"""),
            {"id": worker_id, "state": state, "task": task_id, "tenant": tenant_id},
        )


async def renew_lease(
    engine: AsyncEngine, task_id: str, worker_id: str, lease_seconds: float
) -> dict[str, Any] | None:
    """Extend the lease if this worker still owns the task. Returns the current status, or None if lost."""
    with traced("lease.renew", task_id=task_id, worker=worker_id):
        async with engine.begin() as conn:
            row = (
                await conn.execute(
                    text("""
                    UPDATE tasks SET lease_expires_at = now() + make_interval(secs => :lease)
                    WHERE id = CAST(:id AS uuid) AND lease_owner = :worker
                      AND status IN ('running', 'cancel_requested')
                    RETURNING status"""),
                    {"id": task_id, "worker": worker_id, "lease": lease_seconds},
                )
            ).first()
            return None if row is None else {"status": row.status}
