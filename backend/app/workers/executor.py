"""Executor role: claims a task, runs its steps under a heartbeat and a lease, and records each step.

Restart-safe by construction: a task resumes at steps_done, and each step commits its row and its
ledger effect in one transaction. A lost lease, a cancel request or a deadline stops the loop at
the next step boundary; no stale worker writes past the fence.
"""

import asyncio
import contextlib
import logging
import os
import socket
import time
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncEngine

from ..config import Settings
from ..jobs.pipeline import PipelinePlan, complete_effect_key, notify_effect_key, step_effect_key
from ..policy import budget_allows, retry_backoff_seconds
from ..queue.claim import claim_next
from ..queue.complete import finish
from ..queue.external import deliver_external, mark_external_pending
from ..queue.heartbeat import beat, register_worker, renew_lease
from ..queue.record_step import record_step
from ..queue.requeue import requeue
from ..telemetry import traced

logger = logging.getLogger("p30.executor")
TRANSIENT_CODE = "TRANSIENT_STEP_FAILURE"


class LeaseState:
    """Shared between the step loop and the heartbeat task."""

    def __init__(self) -> None:
        self.status = "running"
        self.lost = False


class Executor:
    def __init__(self, engine: AsyncEngine, settings: Settings) -> None:
        self.engine = engine
        self.settings = settings
        self.worker_id = settings.worker_id

    async def run(self, stop: asyncio.Event) -> None:
        await register_worker(self.engine, self.worker_id, "executor", socket.gethostname(), os.getpid())
        logger.info("worker_started id=%s role=executor", self.worker_id)
        try:
            while not stop.is_set():
                try:
                    task = await claim_next(self.engine, self.worker_id, self.settings.lease_seconds)
                except SQLAlchemyError as exc:
                    logger.warning("claim_failed type=%s", type(exc).__name__)
                    task = None
                if task is None:
                    await self._idle(stop)
                    continue
                await self.run_task(task)
        finally:
            await beat(self.engine, self.worker_id, "stopped")
            logger.info("worker_stopped id=%s", self.worker_id)

    async def _idle(self, stop: asyncio.Event) -> None:
        with contextlib.suppress(SQLAlchemyError):
            await beat(self.engine, self.worker_id, "idle")
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(stop.wait(), timeout=self.settings.poll_interval_seconds)

    async def run_task(self, task: dict[str, Any]) -> None:
        plan = PipelinePlan.from_payload(task["payload"])
        state = LeaseState()
        started = time.monotonic()
        await beat(self.engine, self.worker_id, "busy", task["id"], task["tenant_id"])
        heartbeat = asyncio.create_task(self._heartbeat(task, state))
        with traced("worker.run_task", task_id=task["id"], worker=self.worker_id, attempt=task["attempt"],
                    resumed_from=task["steps_done"]):
            try:
                await self._execute(task, plan, state)
            finally:
                heartbeat.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await heartbeat
                with contextlib.suppress(SQLAlchemyError):
                    await beat(self.engine, self.worker_id, "idle")
        logger.info("task_slot_done task=%s seconds=%.2f", task["id"], time.monotonic() - started)

    async def _heartbeat(self, task: dict[str, Any], state: LeaseState) -> None:
        interval = self.settings.heartbeat_seconds
        while True:
            await asyncio.sleep(interval)
            try:
                await beat(self.engine, self.worker_id, "busy", task["id"], task["tenant_id"])
                renewed = await renew_lease(self.engine, task["id"], self.worker_id, self.settings.lease_seconds)
            except SQLAlchemyError as exc:
                # A missed renewal is survivable: the lease has slack. The sweeper decides if it lapses.
                logger.warning("heartbeat_retry type=%s", type(exc).__name__)
                continue
            if renewed is None:
                state.lost = True
                logger.warning("lease_lost task=%s worker=%s", task["id"], self.worker_id)
                return
            state.status = renewed["status"]

    async def _execute(self, task: dict[str, Any], plan: PipelinePlan, state: LeaseState) -> None:
        engine, wid = self.engine, self.worker_id
        task_id = task["id"]
        for index in range(task["steps_done"], plan.total):
            if state.lost:
                return
            if state.status == "cancel_requested":
                await finish(engine, task, wid, "cancelled", error_code="CANCELLED")
                return
            if task["deadline_at"] <= datetime.now(UTC):
                await finish(engine, task, wid, "deadline_exceeded", error_code="DEADLINE_EXCEEDED")
                return
            if not budget_allows(index, task["budget_units"]):
                await finish(engine, task, wid, "budget_exhausted", error_code="BUDGET_EXHAUSTED")
                return

            kind = plan.kind_of(index)
            step_started = time.monotonic()
            if kind == "compute":
                await asyncio.sleep(plan.step_ms / 1000)
                if index == 0 and task["attempt"] <= plan.transient_failures:
                    await self._transient_failure(task)
                    return
                committed = await record_step(
                    engine, task, wid, index, "compute", step_effect_key(task_id, index),
                    int((time.monotonic() - step_started) * 1000),
                )
            else:
                if not await mark_external_pending(engine, task, wid):
                    return
                await asyncio.sleep(plan.step_ms / 1000)
                with traced("external.call", task_id=task_id):
                    await deliver_external(engine, task, notify_effect_key(task_id))
                if plan.drop_ack:
                    # Testing fault: the remote acted, the ack never reaches the runtime. The lease
                    # lapses and the sweeper records unknown_outcome instead of retrying.
                    logger.warning("ack_dropped task=%s", task_id)
                    return
                committed = await record_step(
                    engine, task, wid, index, "notify", notify_effect_key(task_id),
                    int((time.monotonic() - step_started) * 1000), clear_external=True,
                )
            if not committed:
                return

        await finish(
            engine, task, wid, "succeeded",
            result={
                "steps_committed": plan.total,
                "attempt": task["attempt"],
                "resumed_from_step": task["steps_done"],
                "complete_key": complete_effect_key(task_id),
            },
        )

    async def _transient_failure(self, task: dict[str, Any]) -> None:
        if task["attempt"] < task["max_attempts"]:
            backoff = retry_backoff_seconds(
                task["attempt"], self.settings.backoff_base_seconds, self.settings.backoff_cap_seconds
            )
            await requeue(self.engine, task, self.worker_id, error_code=TRANSIENT_CODE,
                          backoff_seconds=backoff, duration_ms=0)
        else:
            await finish(self.engine, task, self.worker_id, "failed", error_code="RETRIES_EXHAUSTED")
