"""Fenced terminal transition. Locks the row, checks the lease owner and the state machine, then
writes the final status. A worker that lost its lease gets False and writes nothing."""

import json
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from ..errors import TASK_ERROR_CODES
from ..jobs.pipeline import complete_effect_key
from ..lifecycle import ACTIVE, assert_transition
from ..telemetry import traced
from .events import add_audit, add_task_event


async def finish(
    engine: AsyncEngine,
    task: dict[str, Any],
    worker_id: str,
    status: str,
    *,
    error_code: str | None = None,
    result: dict[str, Any] | None = None,
    duration_ms: int = 0,
    request_id: str | None = None,
) -> bool:
    category = TASK_ERROR_CODES.get(error_code) if error_code else None
    with traced("job.finish", task_id=task["id"], status=status):
        async with engine.begin() as conn:
            current = (
                await conn.execute(
                    text("SELECT status, lease_owner, attempt FROM tasks WHERE id = CAST(:id AS uuid) FOR UPDATE"),
                    {"id": task["id"]},
                )
            ).first()
            if current is None or current.lease_owner != worker_id or current.status not in ACTIVE:
                return False
            assert_transition(current.status, status)
            await conn.execute(
                text("""
                UPDATE tasks SET status = :status, error_code = :code, error_category = :category,
                  result = CAST(:result AS jsonb), lease_owner = NULL, lease_expires_at = NULL,
                  external_pending = false, finished_at = now(), updated_at = now()
                WHERE id = CAST(:id AS uuid)"""),
                {
                    "status": status,
                    "code": error_code,
                    "category": category,
                    "result": json.dumps(result) if result is not None else None,
                    "id": task["id"],
                },
            )
            if status == "succeeded":
                await conn.execute(
                    text("""
                    INSERT INTO effects (effect_key, tenant_id, task_id, kind, worker_id)
                    VALUES (:key, :tenant, CAST(:id AS uuid), 'complete', :worker)
                    ON CONFLICT (effect_key) DO NOTHING"""),
                    {"key": complete_effect_key(task["id"]), "tenant": task["tenant_id"],
                     "id": task["id"], "worker": worker_id},
                )
                await conn.execute(
                    text("UPDATE workers SET completed_count = completed_count + 1 WHERE worker_id = :w"),
                    {"w": worker_id},
                )
            await add_task_event(conn, {**task, "attempt": current.attempt}, worker_id, "job.finish",
                                 status, duration_ms, {"error_code": error_code, "category": category})
            await add_audit(conn, task["tenant_id"], f"worker:{worker_id}", "task.finish",
                            f"task/{task['id']}", status, request_id or task["correlation_id"])
            return True
