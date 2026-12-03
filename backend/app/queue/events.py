"""Append-only records written inside a queue transaction: trace events, recovery events, audit."""

import json
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

POLICY_VERSION = "p30-policy-2026-12-03"


async def add_task_event(
    conn: AsyncConnection,
    task: dict[str, Any],
    worker_id: str | None,
    span: str,
    outcome: str,
    duration_ms: int = 0,
    attributes: dict[str, Any] | None = None,
) -> None:
    await conn.execute(
        text("""
        INSERT INTO task_events (task_id, tenant_id, span, worker_id, attempt, outcome, duration_ms,
          correlation_id, attributes)
        VALUES (CAST(:task AS uuid), :tenant, :span, :worker, :attempt, :outcome, :dur, :corr,
          CAST(:attrs AS jsonb))"""),
        {
            "task": task["id"],
            "tenant": task["tenant_id"],
            "span": span,
            "worker": worker_id,
            "attempt": task["attempt"],
            "outcome": outcome,
            "dur": duration_ms,
            "corr": task["correlation_id"],
            "attrs": json.dumps(attributes or {}),
        },
    )


async def add_recovery_event(
    conn: AsyncConnection,
    tenant_id: str,
    task_id: str | None,
    worker_id: str | None,
    kind: str,
    outcome: str,
    detail: dict[str, Any] | None = None,
) -> None:
    await conn.execute(
        text("""
        INSERT INTO recovery_events (tenant_id, task_id, worker_id, kind, outcome, detail)
        VALUES (:tenant, CAST(:task AS uuid), :worker, :kind, :outcome, CAST(:detail AS jsonb))"""),
        {
            "tenant": tenant_id,
            "task": task_id,
            "worker": worker_id,
            "kind": kind,
            "outcome": outcome,
            "detail": json.dumps(detail or {}),
        },
    )


async def add_audit(
    conn: AsyncConnection,
    tenant_id: str,
    actor: str,
    action: str,
    resource: str,
    outcome: str,
    request_id: str,
) -> None:
    await conn.execute(
        text("""
        INSERT INTO audit_events (tenant_id, actor, action, resource, policy_version, outcome, request_id)
        VALUES (:tenant, :actor, :action, :resource, :policy, :outcome, :rid)"""),
        {
            "tenant": tenant_id,
            "actor": actor,
            "action": action,
            "resource": resource,
            "policy": POLICY_VERSION,
            "outcome": outcome,
            "rid": request_id,
        },
    )
