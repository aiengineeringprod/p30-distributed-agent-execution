"""The pipeline job: a fixed plan of idempotent compute steps and an optional notify step.

Compute step i writes ledger effect "<task>:step:<i>" in the same transaction that records the
step, so a re-run after a crash cannot write the effect twice. The notify step calls a remote
system that commits on its own, so its outcome can be unknown if the worker loses the ack.
"""

from dataclasses import dataclass
from typing import Any
from uuid import UUID

STEP_COST_UNITS = 1
JOB_DESCRIPTION = (
    "A fixed plan of idempotent compute steps, optionally followed by one notify step with an "
    "external side effect. Each step costs one budget unit."
)
JOB_FIELDS = {
    "steps": "int 1..6, compute steps (default 3)",
    "step_ms": "int 50..2000, simulated work per step (default 400)",
    "transient_failures": "int 0..2, failures of step 0 before it succeeds (default 0)",
    "notify": "bool, add a notify step with an external effect (default false)",
    "drop_ack": "bool, testing fault that drops the notify acknowledgement (needs notify)",
}


@dataclass(frozen=True)
class PipelinePlan:
    steps: int
    step_ms: int
    transient_failures: int
    notify: bool
    drop_ack: bool

    @classmethod
    def from_payload(cls, payload: dict[str, Any]) -> "PipelinePlan":
        return cls(
            steps=int(payload["steps"]),
            step_ms=int(payload["step_ms"]),
            transient_failures=int(payload["transient_failures"]),
            notify=bool(payload["notify"]),
            drop_ack=bool(payload["drop_ack"]),
        )

    @property
    def total(self) -> int:
        return self.steps + (1 if self.notify else 0)

    def kind_of(self, index: int) -> str:
        return "compute" if index < self.steps else "notify"


def step_effect_key(task_id: str | UUID, index: int) -> str:
    return f"{task_id}:step:{index}"


def notify_effect_key(task_id: str | UUID) -> str:
    return f"{task_id}:notify"


def complete_effect_key(task_id: str | UUID) -> str:
    return f"{task_id}:complete"
