"""Accept a task: an idempotent insert keyed by (tenant, Idempotency-Key)."""

import hashlib
import json
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from ..contracts import Principal, TaskCreate
from ..errors import DomainError
from ..telemetry import traced
from .events import add_audit, add_task_event
from .rows import TASK_COLUMNS, as_task


def request_fingerprint(body: TaskCreate) -> str:
    canonical = json.dumps(body.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()


def plan_payload(body: TaskCreate) -> dict[str, Any]:
    return {
        "steps": body.steps,
        "step_ms": body.step_ms,
        "transient_failures": body.transient_failures,
        "notify": body.notify,
        "drop_ack": body.drop_ack,
    }


async def enqueue(
    engine: AsyncEngine,
    principal: Principal,
    body: TaskCreate,
    idempotency_key: str,
    request_id: str,
) -> tuple[dict[str, Any], bool]:
    """Returns (task, created). A replay with the same body returns the original task."""
    if body.budget_units < body.steps_total():
        raise DomainError(
            422, "BUDGET_INSUFFICIENT",
            f"The plan has {body.steps_total()} steps and needs at least that many budget units",
        )
    fingerprint = request_fingerprint(body)
    with traced("ingress.enqueue", tenant=principal.tenant_id, job_type=body.job_type):
        async with engine.begin() as conn:
            existing = await _find(conn, principal.tenant_id, idempotency_key)
            if existing is not None:
                return _reconcile(existing, fingerprint), False
            inserted = (
                await conn.execute(
                    text(f"""
                    INSERT INTO tasks (tenant_id, caller_id, job_type, purpose, payload, status, priority,
                      max_attempts, budget_units, steps_total, deadline_at, request_hash, idempotency_key,
                      correlation_id)
                    VALUES (:tenant, :caller, :job_type, :purpose, CAST(:payload AS jsonb), 'queued', :priority,
                      :max_attempts, :budget, :steps_total, now() + make_interval(secs => :deadline),
                      :fingerprint, :key, :corr)
                    ON CONFLICT (tenant_id, idempotency_key) WHERE idempotency_key IS NOT NULL DO NOTHING
                    RETURNING {TASK_COLUMNS}"""),
                    {
                        "tenant": principal.tenant_id,
                        "caller": principal.caller_id,
                        "job_type": body.job_type,
                        "purpose": body.purpose,
                        "payload": json.dumps(plan_payload(body)),
                        "priority": body.priority,
                        "max_attempts": body.max_attempts,
                        "budget": body.budget_units,
                        "steps_total": body.steps_total(),
                        "deadline": body.deadline_ms / 1000,
                        "fingerprint": fingerprint,
                        "key": idempotency_key,
                        "corr": body.correlation_id,
                    },
                )
            ).first()
            if inserted is None:
                # A concurrent request with the same key won the race. Reconcile against its row.
                existing = await _find(conn, principal.tenant_id, idempotency_key)
                if existing is None:
                    raise DomainError(409, "IDEMPOTENCY_RACE", "Retry the request with the same key")
                return _reconcile(existing, fingerprint), False
            task = as_task(inserted)
            await add_task_event(conn, task, None, "queue.enqueue", "queued", 0, {"steps_total": task["steps_total"]})
            await add_audit(conn, principal.tenant_id, principal.caller_id, "task.submit",
                            f"task/{task['id']}", "queued", request_id)
            return task, True


def _reconcile(existing: dict[str, Any], fingerprint: str) -> dict[str, Any]:
    if existing["request_hash"] != fingerprint:
        raise DomainError(409, "IDEMPOTENCY_CONFLICT", "This Idempotency-Key was used with a different body")
    return {key: value for key, value in existing.items() if key != "request_hash"}


async def _find(conn, tenant_id: str, key: str) -> dict[str, Any] | None:
    row = (
        await conn.execute(
            text(f"""SELECT {TASK_COLUMNS}, request_hash FROM tasks
            WHERE tenant_id = :tenant AND idempotency_key = :key"""),
            {"tenant": tenant_id, "key": key},
        )
    ).first()
    if row is None:
        return None
    return as_task(row)

