"""Allowlisted source reader for the Code Explained tab. Nothing outside this map is served."""

from pathlib import Path

from .errors import DomainError

APP_ROOT = Path(__file__).resolve().parent

SOURCE_MODULES: dict[str, str] = {
    "contracts": "contracts.py",
    "lifecycle": "lifecycle.py",
    "policy": "policy.py",
    "rows": "queue/rows.py",
    "enqueue": "queue/enqueue.py",
    "claim": "queue/claim.py",
    "heartbeat": "queue/heartbeat.py",
    "record_step": "queue/record_step.py",
    "external": "queue/external.py",
    "complete": "queue/complete.py",
    "recover": "queue/recover.py",
    "executor": "workers/executor.py",
    "sweeper": "workers/sweeper.py",
    "pipeline": "jobs/pipeline.py",
    "main": "main.py",
}


def read_source(module: str) -> tuple[str, str]:
    relative = SOURCE_MODULES.get(module)
    if relative is None:
        raise DomainError(404, "SOURCE_NOT_ALLOWED", "That module is not on the allowlist")
    path = APP_ROOT / relative
    if not path.exists():
        raise DomainError(404, "SOURCE_NOT_FOUND", "The module is not available in this image")
    return relative, path.read_text(encoding="utf-8")
