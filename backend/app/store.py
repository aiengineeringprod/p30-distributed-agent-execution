"""Read models for the API, the Runtime Map and the metrics endpoint. Every tenant-scoped query
filters on tenant_id in SQL; masking of other tenants' identities happens in main.py as well."""

from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from .queue.recover import PLATFORM_TENANT
from .queue.rows import TASK_COLUMNS, as_task


def _rows(result) -> list[dict[str, Any]]:
    return [dict(row._mapping) for row in result.all()]


class Store:
    def __init__(self, engine: AsyncEngine) -> None:
        self.engine = engine

    async def ping(self) -> None:
        async with self.engine.connect() as conn:
            await conn.execute(text("SELECT 1"))

    async def get_task(self, tenant_id: str, task_id: str) -> dict[str, Any] | None:
        async with self.engine.connect() as conn:
            row = (
                await conn.execute(
                    text(f"SELECT {TASK_COLUMNS} FROM tasks WHERE id = CAST(:id AS uuid) AND tenant_id = :tenant"),
                    {"id": task_id, "tenant": tenant_id},
                )
            ).first()
            return None if row is None else as_task(row)

    async def list_tasks(self, tenant_id: str, status: str | None, limit: int) -> list[dict[str, Any]]:
        async with self.engine.connect() as conn:
            result = await conn.execute(
                text(f"""SELECT {TASK_COLUMNS} FROM tasks
                WHERE tenant_id = :tenant AND (CAST(:status AS text) IS NULL OR status = :status)
                ORDER BY created_at DESC, id LIMIT :limit"""),
                {"tenant": tenant_id, "status": status, "limit": limit},
            )
            return [as_task(row) for row in result.all()]

    async def list_steps(self, tenant_id: str, task_id: str) -> list[dict[str, Any]]:
        async with self.engine.connect() as conn:
            result = await conn.execute(
                text("""SELECT s.step_index, s.kind, s.worker_id, s.attempt, s.created_at
                FROM task_steps s JOIN tasks t ON t.id = s.task_id
                WHERE s.task_id = CAST(:id AS uuid) AND t.tenant_id = :tenant
                ORDER BY s.step_index"""),
                {"id": task_id, "tenant": tenant_id},
            )
            return _rows(result)

    async def list_events(self, tenant_id: str, task_id: str) -> list[dict[str, Any]]:
        async with self.engine.connect() as conn:
            result = await conn.execute(
                text("""SELECT e.id, e.span, e.worker_id, e.attempt, e.outcome, e.duration_ms,
                  e.correlation_id, e.attributes, e.at
                FROM task_events e JOIN tasks t ON t.id = e.task_id
                WHERE e.task_id = CAST(:id AS uuid) AND t.tenant_id = :tenant
                ORDER BY e.id"""),
                {"id": task_id, "tenant": tenant_id},
            )
            return _rows(result)

    async def list_audit(self, tenant_id: str, limit: int) -> list[dict[str, Any]]:
        async with self.engine.connect() as conn:
            result = await conn.execute(
                text("""SELECT id, actor, action, resource, policy_version, outcome, request_id, at
                FROM audit_events WHERE tenant_id = :tenant ORDER BY id DESC LIMIT :limit"""),
                {"tenant": tenant_id, "limit": limit},
            )
            return _rows(result)

    async def list_recoveries(self, tenant_id: str, limit: int) -> list[dict[str, Any]]:
        async with self.engine.connect() as conn:
            result = await conn.execute(
                text("""SELECT id, task_id::text AS task_id, worker_id, kind, outcome, detail, at
                FROM recovery_events WHERE tenant_id IN (:tenant, :platform)
                ORDER BY id DESC LIMIT :limit"""),
                {"tenant": tenant_id, "platform": PLATFORM_TENANT, "limit": limit},
            )
            return _rows(result)

    async def snapshot(self, tenant_id: str, dead_after: float) -> dict[str, Any]:
        """Queue depth is an aggregate with no identities. Lists and status counts are tenant-scoped."""
        async with self.engine.connect() as conn:
            server_time = (await conn.execute(text("SELECT now() AS now"))).scalar_one()
            queue_depth = (await conn.execute(text("SELECT count(*) FROM tasks WHERE status = 'queued'"))).scalar_one()
            in_flight_count = (await conn.execute(
                text("SELECT count(*) FROM tasks WHERE status IN ('running','cancel_requested')"))).scalar_one()
            counts = (await conn.execute(
                text("SELECT status, count(*) AS n FROM tasks WHERE tenant_id = :t GROUP BY status"),
                {"t": tenant_id})).all()
            workers = _rows(await conn.execute(
                text("""SELECT worker_id, role, host, pid,
                  CASE WHEN state IN ('idle','busy') AND heartbeat_at < now() - make_interval(secs => :dead)
                    THEN 'dead' ELSE state END AS state,
                  current_task_id::text AS current_task_id, current_tenant,
                  CAST(EXTRACT(EPOCH FROM (now() - heartbeat_at)) * 1000 AS integer) AS heartbeat_age_ms,
                  completed_count, recovered_count
                FROM workers ORDER BY role DESC, worker_id"""), {"dead": dead_after}))
            queued = _rows(await conn.execute(
                text("""SELECT id::text AS task_id, tenant_id, priority, attempt, available_at FROM tasks
                WHERE status = 'queued' AND tenant_id = :t ORDER BY priority DESC, created_at LIMIT 20"""),
                {"t": tenant_id}))
            in_flight = _rows(await conn.execute(
                text("""SELECT id::text AS task_id, tenant_id, job_type, status, lease_owner, attempt,
                  steps_done, steps_total, lease_expires_at FROM tasks
                WHERE status IN ('running','cancel_requested') AND tenant_id = :t
                ORDER BY lease_expires_at NULLS LAST LIMIT 50"""), {"t": tenant_id}))
            recoveries = await self.list_recoveries(tenant_id, 25)
        return {
            "server_time": server_time,
            "queue_depth": int(queue_depth),
            "in_flight_count": int(in_flight_count),
            "counts_by_status": {row.status: int(row.n) for row in counts},
            "workers": workers,
            "queued": queued,
            "in_flight": in_flight,
            "recoveries": recoveries,
        }

    async def metrics(self, tenant_id: str) -> dict[str, Any]:
        async with self.engine.connect() as conn:
            counts = (await conn.execute(
                text("SELECT status, count(*) AS n FROM tasks WHERE tenant_id = :t GROUP BY status"),
                {"t": tenant_id})).all()
            completed_last_minute = (await conn.execute(
                text("""SELECT count(*) FROM tasks WHERE tenant_id = :t AND status = 'succeeded'
                AND finished_at > now() - interval '1 minute'"""), {"t": tenant_id})).scalar_one()
            pct = (await conn.execute(
                text("""SELECT
                  percentile_cont(0.5) WITHIN GROUP (ORDER BY EXTRACT(EPOCH FROM (finished_at - created_at)) * 1000) AS p50,
                  percentile_cont(0.95) WITHIN GROUP (ORDER BY EXTRACT(EPOCH FROM (finished_at - created_at)) * 1000) AS p95,
                  percentile_cont(0.99) WITHIN GROUP (ORDER BY EXTRACT(EPOCH FROM (finished_at - created_at)) * 1000) AS p99
                FROM tasks WHERE tenant_id = :t AND status = 'succeeded'"""), {"t": tenant_id})).first()
            steps = (await conn.execute(
                text("""SELECT count(*) FROM task_steps s JOIN tasks t ON t.id = s.task_id
                WHERE t.tenant_id = :t"""), {"t": tenant_id})).scalar_one()
            avg_attempts = (await conn.execute(
                text("SELECT avg(attempt) FROM tasks WHERE tenant_id = :t AND finished_at IS NOT NULL"),
                {"t": tenant_id})).scalar_one()
        by_status = {row.status: int(row.n) for row in counts}
        return {
            "tenant_id": tenant_id,
            "tasks_total": sum(by_status.values()),
            "counts_by_status": by_status,
            "completed_last_minute": int(completed_last_minute),
            "latency_ms": {
                "p50": _num(pct.p50), "p95": _num(pct.p95), "p99": _num(pct.p99),
            },
            "steps_committed_total": int(steps),
            "average_attempts": _num(avg_attempts),
        }

    async def gauges(self) -> dict[str, Any]:
        async with self.engine.connect() as conn:
            queue_depth = (await conn.execute(text("SELECT count(*) FROM tasks WHERE status = 'queued'"))).scalar_one()
            in_flight = (await conn.execute(
                text("SELECT count(*) FROM tasks WHERE status IN ('running','cancel_requested')"))).scalar_one()
            workers = (await conn.execute(
                text("""SELECT count(*) FROM workers WHERE state IN ('idle','busy')
                AND heartbeat_at > now() - interval '5 seconds'"""))).scalar_one()
            recoveries = (await conn.execute(text("SELECT count(*) FROM recovery_events"))).scalar_one()
            by_status = (await conn.execute(text("SELECT status, count(*) FROM tasks GROUP BY status"))).all()
        return {
            "queue_depth": int(queue_depth),
            "in_flight": int(in_flight),
            "workers_alive": int(workers),
            "recovery_events": int(recoveries),
            "tasks_by_status": {row[0]: int(row[1]) for row in by_status},
        }


def _num(value: Any) -> float | None:
    return None if value is None else round(float(value), 2)
