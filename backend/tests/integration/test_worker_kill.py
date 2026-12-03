"""OS-level failure test. Real worker processes run the same entry point as production. The victim
receives SIGKILL while it holds a task mid-way through its steps. Nothing runs in its finally block,
so recovery depends only on what was committed. The task must complete exactly once."""

import asyncio
import os
import signal
import subprocess
import sys
from pathlib import Path

import pytest
from sqlalchemy import text

from app.contracts import Principal
from app.queue.enqueue import enqueue
from tests.helpers import task_body

pytestmark = [pytest.mark.db, pytest.mark.kill]
BACKEND = Path(__file__).resolve().parents[2]
OPERATOR = Principal(tenant_id="learning-lab", caller_id="eng", role="operator")


def _spawn(role: str, worker_id: str, database_url: str, log_dir: Path) -> subprocess.Popen:
    env = {
        **os.environ,
        "DATABASE_URL": database_url,
        "AUTH_KEYS": "{}",
        "WORKER_ID": worker_id,
        "LEASE_SECONDS": "2",
        "HEARTBEAT_SECONDS": "0.3",
        "DEAD_AFTER_SECONDS": "1",
        "SWEEP_INTERVAL_SECONDS": "0.3",
        "POLL_INTERVAL_SECONDS": "0.05",
        "BACKOFF_BASE_SECONDS": "0.05",
        "BACKOFF_CAP_SECONDS": "0.2",
        "PYTHONPATH": str(BACKEND),
        "PYTHONUNBUFFERED": "1",
    }
    with open(log_dir / f"{worker_id}.log", "w") as log:
        return subprocess.Popen(
            [sys.executable, "-m", "app.workers.main", "--role", role],
            cwd=BACKEND, env=env, stdout=log, stderr=subprocess.STDOUT,
        )


async def _row(engine, sql: str, **params):
    async with engine.connect() as conn:
        return (await conn.execute(text(sql), params)).first()


async def _wait(predicate, seconds: float, label: str):
    deadline = asyncio.get_running_loop().time() + seconds
    while asyncio.get_running_loop().time() < deadline:
        if await predicate():
            return
        await asyncio.sleep(0.1)
    raise AssertionError(f"timed out waiting for: {label}")


async def test_sigkill_mid_task_recovers_and_completes_exactly_once(engine, settings, tmp_path):
    task, _ = await enqueue(
        engine, OPERATOR,
        task_body(steps=4, step_ms=700, budget_units=6, max_attempts=3, deadline_ms=60000, notify=False),
        "kill-exactly-once", "req-kill",
    )
    task_id = task["id"]
    processes: list[subprocess.Popen] = []

    async def holding(worker: str):
        row = await _row(engine, "SELECT status, lease_owner, steps_done FROM tasks WHERE id = CAST(:i AS uuid)",
                         i=task_id)
        return row.status == "running" and row.lease_owner == worker and 1 <= row.steps_done < 4

    try:
        processes.append(_spawn("sweeper", "sweeper-kill", settings.database_url, tmp_path))
        victim = _spawn("executor", "exec-victim", settings.database_url, tmp_path)
        processes.append(victim)

        await _wait(lambda: holding("exec-victim"), 20, "victim commits step 0 and holds the task")
        os.kill(victim.pid, signal.SIGKILL)
        assert victim.wait(timeout=5) == -signal.SIGKILL

        processes.append(_spawn("executor", "exec-survivor", settings.database_url, tmp_path))

        async def done():
            row = await _row(engine, "SELECT status FROM tasks WHERE id = CAST(:i AS uuid)", i=task_id)
            return row.status == "succeeded"

        await _wait(done, 45, "task succeeds after recovery")
    finally:
        for process in processes:
            if process.poll() is None:
                process.kill()
                process.wait(timeout=5)

    final = await _row(engine, """SELECT status, attempt, steps_done, steps_total, result
        FROM tasks WHERE id = CAST(:i AS uuid)""", i=task_id)
    assert final.status == "succeeded"
    assert final.attempt >= 2
    assert final.steps_done == final.steps_total == 4
    assert final.result["resumed_from_step"] >= 1

    async with engine.connect() as conn:
        steps = (await conn.execute(text("SELECT count(*) FROM task_steps WHERE task_id = CAST(:i AS uuid)"),
                                    {"i": task_id})).scalar_one()
        step_effects = (await conn.execute(text(
            "SELECT count(*) FROM effects WHERE task_id = CAST(:i AS uuid) AND kind = 'compute'"),
            {"i": task_id})).scalar_one()
        completions = (await conn.execute(text(
            "SELECT count(*) FROM effects WHERE task_id = CAST(:i AS uuid) AND kind = 'complete'"),
            {"i": task_id})).scalar_one()
        recovery = (await conn.execute(text(
            "SELECT detail->>'from_worker' AS from_worker FROM recovery_events "
            "WHERE task_id = CAST(:i AS uuid) AND kind = 'task.recovered'"), {"i": task_id})).first()
        victim_state = (await conn.execute(text(
            "SELECT state, recovered_count FROM workers WHERE worker_id = 'exec-victim'"))).first()

    assert steps == 4, "each step is recorded once"
    assert step_effects == 4, "each compute effect lands exactly once"
    assert completions == 1, "the task completes exactly once"
    assert recovery is not None and recovery.from_worker == "exec-victim"
    assert victim_state.state == "dead"
    assert victim_state.recovered_count == 1
