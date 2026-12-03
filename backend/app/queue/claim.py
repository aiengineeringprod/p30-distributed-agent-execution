"""Claim the next queued task. FOR UPDATE SKIP LOCKED lets concurrent workers take different rows
without waiting on each other, and the UPDATE makes the claim and the lease one atomic write."""

from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from ..telemetry import traced
from .events import add_task_event
from .rows import TASK_COLUMNS, as_task

CLAIM_SQL = f"""
WITH picked AS (
  SELECT id AS picked_id FROM tasks
  WHERE status = 'queued' AND available_at <= now()
  ORDER BY priority DESC, created_at, id
  FOR UPDATE SKIP LOCKED
  LIMIT 1
)
UPDATE tasks AS t
SET status = 'running',
    attempt = t.attempt + 1,
    lease_owner = :worker,
    lease_expires_at = now() + make_interval(secs => :lease),
    updated_at = now()
FROM picked
WHERE t.id = picked.picked_id
RETURNING {TASK_COLUMNS}
"""


async def claim_next(engine: AsyncEngine, worker_id: str, lease_seconds: float) -> dict[str, Any] | None:
    """Returns the claimed task, or None when no queued work is ready."""
    with traced("queue.claim", worker=worker_id) as span:
        async with engine.begin() as conn:
            row = (await conn.execute(text(CLAIM_SQL), {"worker": worker_id, "lease": lease_seconds})).first()
            if row is None:
                span.set_attribute("claimed", False)
                return None
            task = as_task(row)
            span.set_attribute("claimed", True)
            span.set_attribute("task_id", task["id"])
            await add_task_event(conn, task, worker_id, "queue.claim", "claimed", 0,
                                 {"lease_seconds": lease_seconds})
            return task
