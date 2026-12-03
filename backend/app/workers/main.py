"""Worker process entry point. Start one process per worker identity:

    python -m app.workers.main --role executor
    python -m app.workers.main --role sweeper

Several executor processes compete for the same queue. Killing one with SIGKILL is safe: its
heartbeat stops, the sweeper marks it dead, and its unfinished task is recovered by another worker.
"""

import argparse
import asyncio
import logging
import signal
from dataclasses import replace

from ..config import Settings
from ..db import create_engine
from ..telemetry import configure_tracing
from .executor import Executor
from .sweeper import Sweeper


async def main(role: str | None) -> None:
    settings = Settings.from_env()
    if role:
        settings = replace(settings, worker_role=role)
    if settings.worker_role not in ("executor", "sweeper"):
        raise SystemExit(f"Unknown worker role: {settings.worker_role}")
    engine = create_engine(settings.database_url)
    tracing = configure_tracing()
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, stop.set)
    try:
        if settings.worker_role == "sweeper":
            await Sweeper(engine, settings).run(stop)
        else:
            await Executor(engine, settings).run(stop)
    finally:
        await engine.dispose()
        if tracing:
            tracing.shutdown()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="P30 worker process")
    parser.add_argument("--role", choices=["executor", "sweeper"], default=None)
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    asyncio.run(main(args.role))
