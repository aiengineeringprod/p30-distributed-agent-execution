"""Notify-step external call. The worker marks intent (fenced), the remote system commits on its
own, and only then does the worker ack through record_step. If the ack is lost, the outcome is
unknown: the remote may have acted, and the runtime never guesses."""

from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from ..telemetry import traced


async def mark_external_pending(engine: AsyncEngine, task: dict[str, Any], worker_id: str) -> bool:
    """Fenced write before the remote call. False means the lease is no longer this worker's."""
    async with engine.begin() as conn:
        row = (
            await conn.execute(
                text("""
                UPDATE tasks SET external_pending = true, updated_at = now()
                WHERE id = CAST(:id AS uuid) AND lease_owner = :worker
                  AND status IN ('running', 'cancel_requested')
                RETURNING id"""),
                {"id": task["id"], "worker": worker_id},
            )
        ).first()
        return row is not None


async def deliver_external(engine: AsyncEngine, task: dict[str, Any], key: str) -> bool:
    """Simulated remote system. Its row commits independently; the idempotency key keeps it single."""
    with traced("external.deliver", task_id=task["id"]) as span:
        async with engine.begin() as conn:
            row = (
                await conn.execute(
                    text("""
                    INSERT INTO external_deliveries (idempotency_key, tenant_id, task_id)
                    VALUES (:key, :tenant, CAST(:id AS uuid))
                    ON CONFLICT (idempotency_key) DO NOTHING
                    RETURNING idempotency_key"""),
                    {"key": key, "tenant": task["tenant_id"], "id": task["id"]},
                )
            ).first()
            span.set_attribute("first_delivery", row is not None)
            return row is not None
