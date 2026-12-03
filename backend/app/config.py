"""Runtime configuration. Secrets and tuning arrive via the environment, never from source."""

import json
import os
from dataclasses import dataclass, field

from .contracts import Principal


@dataclass(frozen=True)
class Settings:
    database_url: str
    auth_keys: dict[str, Principal] = field(default_factory=dict)
    lease_seconds: float = 4.0
    heartbeat_seconds: float = 1.0
    dead_after_seconds: float = 3.0
    sweep_interval_seconds: float = 1.0
    poll_interval_seconds: float = 0.2
    backoff_base_seconds: float = 0.5
    backoff_cap_seconds: float = 4.0
    worker_id: str = "worker-local"
    worker_role: str = "executor"

    @classmethod
    def from_env(cls) -> "Settings":
        raw_keys = json.loads(os.getenv("AUTH_KEYS", "{}"))
        if not isinstance(raw_keys, dict):
            raise ValueError("AUTH_KEYS must be a JSON object")
        if any(len(key) < 32 or key.startswith("replace-") for key in raw_keys):
            raise ValueError("Every API key must be random and at least 32 characters")
        return cls(
            database_url=os.environ["DATABASE_URL"],
            auth_keys={key: Principal.model_validate(value) for key, value in raw_keys.items()},
            lease_seconds=float(os.getenv("LEASE_SECONDS", "4")),
            heartbeat_seconds=float(os.getenv("HEARTBEAT_SECONDS", "1")),
            dead_after_seconds=float(os.getenv("DEAD_AFTER_SECONDS", "3")),
            sweep_interval_seconds=float(os.getenv("SWEEP_INTERVAL_SECONDS", "1")),
            poll_interval_seconds=float(os.getenv("POLL_INTERVAL_SECONDS", "0.2")),
            backoff_base_seconds=float(os.getenv("BACKOFF_BASE_SECONDS", "0.5")),
            backoff_cap_seconds=float(os.getenv("BACKOFF_CAP_SECONDS", "4")),
            worker_id=os.getenv("WORKER_ID", "worker-local"),
            worker_role=os.getenv("WORKER_ROLE", "executor"),
        )

    def require_keys(self) -> None:
        if not self.auth_keys:
            raise ValueError("AUTH_KEYS must define at least one principal for the API")
