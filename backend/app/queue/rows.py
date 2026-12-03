"""Column list and row conversion shared by the queue operations."""

import json
from typing import Any

TASK_COLUMNS = """id::text AS id, tenant_id, caller_id, job_type, purpose, payload, status, priority,
  attempt, max_attempts, budget_units, steps_total, steps_done, deadline_at, available_at,
  lease_owner, lease_expires_at, external_pending, error_code, error_category, result,
  correlation_id, created_at, updated_at, finished_at"""


def as_task(row: Any) -> dict[str, Any]:
    task = dict(row._mapping)
    if isinstance(task.get("payload"), str):
        task["payload"] = json.loads(task["payload"])
    return task


VIEW_FIELDS = (
    "id", "tenant_id", "caller_id", "job_type", "purpose", "status", "priority", "attempt",
    "max_attempts", "budget_units", "steps_total", "steps_done", "deadline_at", "available_at",
    "lease_owner", "lease_expires_at", "external_pending", "error_code", "error_category", "result",
    "correlation_id", "created_at", "updated_at", "finished_at",
)


def task_view(task: dict[str, Any]) -> dict[str, Any]:
    """Public shape of a task. The stored payload is exposed only as the plan it describes."""
    return {**{key: task.get(key) for key in VIEW_FIELDS}, "plan": dict(task.get("payload") or {})}
