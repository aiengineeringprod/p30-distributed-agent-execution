"""Record one compute or notify step as done. This is the idempotent step commit.

In one transaction: fence on the lease, insert the step row, insert the ledger effect, and
advance steps_done. Each insert is ON CONFLICT DO NOTHING, so a replay after a crash writes
nothing new. If the lease was lost, nothing is written and the caller must stop.
"""

from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from ..telemetry import traced
from .events import add_task_event


async def record_step(
    engine: AsyncEngine,
    task: dict[str, Any],
    worker_id: str,
    index: int,
    kind: str,
    effect_key: str,
    duration_ms: int,
    *,
    clear_external: bool = False,
) -> bool:
    with traced("step.record", task_id=task["id"], step_index=index, kind=kind) as span:
        async with engine.begin() as conn:
            owned = (
                await conn.execute(
                    text("""
                    UPDATE tasks SET updated_at = now(),
                      steps_done = GREATEST(steps_done, :next),
                      external_pending = CASE WHEN CAST(:clear AS boolean) THEN false ELSE external_pending END
                    WHERE id = CAST(:id AS uuid) AND lease_owner = :worker
                      AND status IN ('running', 'cancel_requested')
                    RETURNING attempt"""),
                    {"id": task["id"], "worker": worker_id, "next": index + 1, "clear": clear_external},
                )
            ).first()
            if owned is None:
                span.set_attribute("fenced", True)
                return False
            inserted = (
                await conn.execute(
                    text("""
                    INSERT INTO task_steps (task_id, step_index, kind, worker_id, attempt)
                    VALUES (CAST(:id AS uuid), :index, :kind, :worker, :attempt)
                    ON CONFLICT (task_id, step_index) DO NOTHING
                    RETURNING step_index"""),
                    {"id": task["id"], "index": index, "kind": kind, "worker": worker_id,
                     "attempt": owned.attempt},
                )
            ).first()
            if inserted is not None:
                await conn.execute(
                    text("""
                    INSERT INTO effects (effect_key, tenant_id, task_id, kind, worker_id)
                    VALUES (:key, :tenant, CAST(:id AS uuid), :kind, :worker)
                    ON CONFLICT (effect_key) DO NOTHING"""),
                    {"key": effect_key, "tenant": task["tenant_id"], "id": task["id"], "kind": kind,
                     "worker": worker_id},
                )
            outcome = "committed" if inserted is not None else "replayed"
            span.set_attribute("outcome", outcome)
            await add_task_event(conn, {**task, "attempt": owned.attempt}, worker_id, "step.commit",
                                 outcome, duration_ms, {"step_index": index, "kind": kind})
            return True
