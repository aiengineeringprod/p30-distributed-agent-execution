"""Cancellation. A queued task is cancelled at once. A running task is marked cancel_requested and
stops at its next step boundary, where the worker records cancelled through the fenced finish."""

from typing import Any
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from ..contracts import Principal
from ..telemetry import traced
from .events import add_audit, add_task_event
from .rows import TASK_COLUMNS, as_task


async def request_cancel(
    engine: AsyncEngine, principal: Principal, task_id: str, request_id: str
) -> dict[str, Any] | None:
    """Returns the task after the request, or None when it is not visible to this tenant."""
    try:
        UUID(task_id)
    except ValueError:
        return None
    with traced("job.cancel_request", task_id=task_id):
        async with engine.begin() as conn:
            current = (
                await conn.execute(
                    text(f"SELECT {TASK_COLUMNS} FROM tasks WHERE id = CAST(:id AS uuid) AND tenant_id = :tenant FOR UPDATE"),
                    {"id": task_id, "tenant": principal.tenant_id},
                )
            ).first()
            if current is None:
                return None
            task = as_task(current)
            if task["status"] == "queued":
                await conn.execute(
                    text("""
                    UPDATE tasks SET status = 'cancelled', error_code = 'CANCELLED', error_category = 'conflict',
                      finished_at = now(), updated_at = now()
                    WHERE id = CAST(:id AS uuid)"""),
                    {"id": task_id},
                )
                await add_task_event(conn, task, None, "job.cancel", "cancelled", 0, {"from": "queued"})
            elif task["status"] == "running":
                await conn.execute(
                    text("UPDATE tasks SET status = 'cancel_requested', updated_at = now() WHERE id = CAST(:id AS uuid)"),
                    {"id": task_id},
                )
                await add_task_event(conn, task, task["lease_owner"], "job.cancel", "cancel_requested", 0,
                                     {"from": "running"})
            await add_audit(conn, principal.tenant_id, principal.caller_id, "task.cancel",
                            f"task/{task_id}", task["status"], request_id)
            fresh = (
                await conn.execute(
                    text(f"SELECT {TASK_COLUMNS} FROM tasks WHERE id = CAST(:id AS uuid)"), {"id": task_id}
                )
            ).first()
            return as_task(fresh)

