"""Shared builders for tests. Bodies default to a valid, small pipeline."""

from app.contracts import TaskCreate


def task_body(**overrides) -> TaskCreate:
    data = {
        "job_type": "pipeline",
        "purpose": "Exercise the distributed runtime",
        "steps": 3,
        "step_ms": 50,
        "budget_units": 10,
        "max_attempts": 3,
        "deadline_ms": 30000,
        "priority": 0,
        "correlation_id": "req-test-0001",
    }
    data.update(overrides)
    return TaskCreate(**data)
