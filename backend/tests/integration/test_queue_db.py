"""Queue behaviour against a real PostgreSQL database: claims, fencing, idempotent steps, recovery."""

import asyncio

import pytest
from sqlalchemy import text

from app.contracts import Principal
from app.jobs.pipeline import PipelinePlan, step_effect_key
from app.queue.cancel import request_cancel
from app.queue.claim import claim_next
from app.queue.complete import finish
from app.queue.enqueue import enqueue
from app.queue.heartbeat import renew_lease
from app.queue.record_step import record_step
from app.queue.recover import mark_dead_workers, reclaim_orphans
from tests.helpers import task_body

pytestmark = pytest.mark.db
OPERATOR = Principal(tenant_id="learning-lab", caller_id="eng", role="operator")


async def _submit(engine, key: str, **overrides):
    task, created = await enqueue(engine, OPERATOR, task_body(**overrides), key, "req-1")
    assert created
    return task


async def _count(engine, sql: str, **params) -> int:
    async with engine.connect() as conn:
        return (await conn.execute(text(sql), params)).scalar_one()


async def test_replay_with_same_key_and_body_returns_the_original_task(engine):
    first, created = await enqueue(engine, OPERATOR, task_body(), "key-1", "req-1")
    again, created_again = await enqueue(engine, OPERATOR, task_body(), "key-1", "req-2")
    assert created is True and created_again is False
    assert first["id"] == again["id"]


async def test_same_key_with_a_different_body_is_a_conflict(engine):
    from app.errors import DomainError

    await enqueue(engine, OPERATOR, task_body(steps=2), "key-2", "req-1")
    with pytest.raises(DomainError) as caught:
        await enqueue(engine, OPERATOR, task_body(steps=3), "key-2", "req-1")
    assert caught.value.code == "IDEMPOTENCY_CONFLICT"


async def test_concurrent_claims_take_distinct_tasks_with_skip_locked(engine):
    for index in range(6):
        await _submit(engine, f"skip-{index}")
    claims = await asyncio.gather(*(claim_next(engine, f"w{i}", 5) for i in range(8)))
    won = [c["id"] for c in claims if c is not None]
    assert len(won) == 6
    assert len(set(won)) == 6
    assert claims.count(None) == 2


async def test_higher_priority_is_claimed_first(engine):
    await _submit(engine, "low", priority=0)
    high = await _submit(engine, "high", priority=9)
    claimed = await claim_next(engine, "w1", 5)
    assert claimed["id"] == high["id"]


async def test_stale_owner_cannot_renew_finish_or_record(engine):
    task = await _submit(engine, "fence-1")
    claimed = await claim_next(engine, "owner-a", 5)
    assert claimed["id"] == task["id"]
    assert await renew_lease(engine, task["id"], "owner-b", 5) is None
    assert await record_step(engine, claimed, "owner-b", 0, "compute", step_effect_key(task["id"], 0), 1) is False
    assert await finish(engine, claimed, "owner-b", "succeeded") is False
    assert await renew_lease(engine, task["id"], "owner-a", 5) == {"status": "running"}


async def test_replayed_step_writes_its_ledger_effect_exactly_once(engine):
    task = await _submit(engine, "step-1")
    claimed = await claim_next(engine, "owner-a", 5)
    key = step_effect_key(task["id"], 0)
    assert await record_step(engine, claimed, "owner-a", 0, "compute", key, 1) is True
    assert await record_step(engine, claimed, "owner-a", 0, "compute", key, 1) is True
    assert await _count(engine, "SELECT count(*) FROM effects WHERE effect_key = :k", k=key) == 1
    assert await _count(engine, "SELECT count(*) FROM task_steps WHERE task_id = CAST(:t AS uuid)",
                        t=task["id"]) == 1


async def test_queued_cancel_is_immediate_and_running_cancel_is_cooperative(engine):
    queued = await _submit(engine, "cancel-q")
    cancelled = await request_cancel(engine, OPERATOR, queued["id"], "req-c1")
    assert cancelled["status"] == "cancelled"
    running = await _submit(engine, "cancel-r")
    await claim_next(engine, "owner-a", 5)
    requested = await request_cancel(engine, OPERATOR, running["id"], "req-c2")
    assert requested["status"] == "cancel_requested"


async def test_other_tenants_cannot_see_or_cancel_a_task(engine):
    task = await _submit(engine, "tenant-1")
    partner = Principal(tenant_id="partner-team", caller_id="x", role="operator")
    assert await request_cancel(engine, partner, task["id"], "req-x") is None


async def test_dead_worker_task_is_requeued_and_resumes_from_committed_step(engine):
    task = await _submit(engine, "recover-1", steps=3)
    claimed = await claim_next(engine, "dead-worker", 5)
    await record_step(engine, claimed, "dead-worker", 0, "compute", step_effect_key(task["id"], 0), 1)
    async with engine.begin() as conn:
        await conn.execute(text("""INSERT INTO workers (worker_id, role, host, pid, state, heartbeat_at)
            VALUES ('dead-worker','executor','h',1,'busy', now() - interval '60 seconds')"""))
    dead = await mark_dead_workers(engine, 1.0)
    assert [d["worker_id"] for d in dead] == ["dead-worker"]
    reclaimed = await reclaim_orphans(engine, backoff_base=0.0, backoff_cap=0.0)
    assert reclaimed[0]["outcome"] == "queued"
    assert reclaimed[0]["kind"] == "task.recovered"
    async with engine.connect() as conn:
        row = (await conn.execute(text("SELECT status, steps_done, attempt FROM tasks WHERE id = CAST(:i AS uuid)"),
                                  {"i": task["id"]})).first()
    assert (row.status, row.steps_done, row.attempt) == ("queued", 1, 1)
    resumed = await claim_next(engine, "survivor", 5)
    assert resumed["steps_done"] == 1 and resumed["attempt"] == 2


async def test_unknown_outcome_is_recorded_and_never_retried(engine):
    task = await _submit(engine, "unknown-1", notify=True, drop_ack=True)
    claimed = await claim_next(engine, "ack-lost", 5)
    async with engine.begin() as conn:
        await conn.execute(text("UPDATE tasks SET external_pending = true WHERE id = CAST(:i AS uuid)"),
                           {"i": claimed["id"]})
        await conn.execute(text("UPDATE tasks SET lease_expires_at = now() - interval '1 second' WHERE id = CAST(:i AS uuid)"),
                           {"i": claimed["id"]})
    reclaimed = await reclaim_orphans(engine, backoff_base=0.0, backoff_cap=0.0)
    assert reclaimed[0]["outcome"] == "unknown_outcome"
    async with engine.connect() as conn:
        status = (await conn.execute(text("SELECT status FROM tasks WHERE id = CAST(:i AS uuid)"),
                                     {"i": task["id"]})).scalar_one()
    assert status == "unknown_outcome"


async def test_deadline_passed_during_recovery_ends_the_task(engine):
    task = await _submit(engine, "deadline-1")
    claimed = await claim_next(engine, "late-worker", 5)
    async with engine.begin() as conn:
        await conn.execute(text("UPDATE tasks SET deadline_at = now() - interval '1 second', "
                                "lease_expires_at = now() - interval '1 second' WHERE id = CAST(:i AS uuid)"),
                           {"i": claimed["id"]})
    reclaimed = await reclaim_orphans(engine, backoff_base=0.0, backoff_cap=0.0)
    assert reclaimed[0]["outcome"] == "deadline_exceeded"
    assert task["id"] == claimed["id"]


async def test_finish_writes_one_completion_effect_and_is_fenced(engine):
    task = await _submit(engine, "finish-1", steps=1)
    claimed = await claim_next(engine, "owner-a", 5)
    assert await finish(engine, claimed, "owner-a", "succeeded", result={"ok": True}) is True
    assert await finish(engine, claimed, "owner-a", "succeeded", result={"ok": True}) is False
    assert await _count(engine, "SELECT count(*) FROM effects WHERE task_id = CAST(:t AS uuid) AND kind = 'complete'",
                        t=task["id"]) == 1


def test_plan_total_matches_the_submitted_budget_check():
    assert PipelinePlan.from_payload({"steps": 2, "step_ms": 50, "transient_failures": 0,
                                      "notify": True, "drop_ack": False}).total == 3
