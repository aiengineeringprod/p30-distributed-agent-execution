"""Schedule a retry after a transient step failure. The lease is released and the task waits
for its backoff. The attempt count and the committed steps are kept, so the retry resumes."""

from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from ..lifecycle import assert_transition
from ..telemetry import traced
from .events import add_recovery_event, add_task_event


async def requeue(
    engine: AsyncEngine,
    task: dict[str, Any],
    worker_id: str,
    *,
    error_code: str,
    backoff_seconds: float,
    duration_ms: int,
) -> bool:
    with traced("job.retry", task_id=task["id"], backoff_seconds=backoff_seconds):
        async with engine.begin() as conn:
            current = (
                await conn.execute(
                    text("SELECT status, lease_owner FROM tasks WHERE id = CAST(:id AS uuid) FOR UPDATE"),
                    {"id": task["id"]},
                )
            ).first()
            if current is None or current.lease_owner != worker_id or current.status != "running":
                return False
            assert_transition(current.status, "queued")
            await conn.execute(
                text("""
                UPDATE tasks SET status = 'queued', error_code = :code, error_category = 'dependency_timeout',
                  lease_owner = NULL, lease_expires_at = NULL,
                  available_at = now() + make_interval(secs => :backoff), updated_at = now()
                WHERE id = CAST(:id AS uuid)"""),
                {"code": error_code, "backoff": backoff_seconds, "id": task["id"]},
            )
            await add_task_event(conn, task, worker_id, "job.retry_scheduled", "queued", duration_ms,
                                 {"error_code": error_code, "backoff_seconds": backoff_seconds})
            await add_recovery_event(conn, task["tenant_id"], task["id"], worker_id, "task.retry_scheduled",
                                     "queued", {"error_code": error_code, "backoff_seconds": backoff_seconds})
            return True
