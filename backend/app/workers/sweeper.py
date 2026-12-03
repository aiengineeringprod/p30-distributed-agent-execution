"""Recovery role: finds dead workers and orphaned tasks, then decides what happens to each task.

The sweeper runs in its own process. It never executes steps. It is the only role that reclaims a
lease from another worker, and the fence in the executor means a reclaimed worker cannot write.
"""

import asyncio
import logging
import os
import socket

from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncEngine

from ..config import Settings
from ..queue.heartbeat import beat, register_worker
from ..queue.recover import mark_dead_workers, reclaim_orphans

logger = logging.getLogger("p30.sweeper")


class Sweeper:
    def __init__(self, engine: AsyncEngine, settings: Settings) -> None:
        self.engine = engine
        self.settings = settings
        self.worker_id = settings.worker_id

    async def run(self, stop: asyncio.Event) -> None:
        await register_worker(self.engine, self.worker_id, "sweeper", socket.gethostname(), os.getpid())
        logger.info("worker_started id=%s role=sweeper", self.worker_id)
        try:
            while not stop.is_set():
                await self.sweep_once()
                with_timeout = self.settings.sweep_interval_seconds
                try:
                    await asyncio.wait_for(stop.wait(), timeout=with_timeout)
                except TimeoutError:
                    pass
        finally:
            await beat(self.engine, self.worker_id, "stopped")

    async def sweep_once(self) -> tuple[int, int]:
        """One pass. Returns (workers_marked_dead, tasks_reclaimed)."""
        try:
            await beat(self.engine, self.worker_id, "idle")
            dead = await mark_dead_workers(self.engine, self.settings.dead_after_seconds)
            reclaimed = await reclaim_orphans(
                self.engine,
                backoff_base=self.settings.backoff_base_seconds,
                backoff_cap=self.settings.backoff_cap_seconds,
            )
        except SQLAlchemyError as exc:
            logger.warning("sweep_failed type=%s", type(exc).__name__)
            return 0, 0
        if dead or reclaimed:
            logger.info("sweep dead_workers=%d reclaimed=%d", len(dead), len(reclaimed))
        return len(dead), len(reclaimed)
