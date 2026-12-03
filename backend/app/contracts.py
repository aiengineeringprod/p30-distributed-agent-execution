"""Versioned request, response and status contracts for distributed agent execution (p30.v1).

Tenant identity is never accepted from the request body: it comes only from the authenticated
principal. Every body model forbids unknown fields, so a typo in a field name fails loudly.
"""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

CONTRACT_VERSION = "p30.v1"
TENANT_PATTERN = r"^[a-z0-9][a-z0-9-]{2,39}$"
IDENT_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,63}$"

Role = Literal["operator", "viewer"]
TaskStatus = Literal[
    "queued",
    "running",
    "cancel_requested",
    "succeeded",
    "failed",
    "cancelled",
    "deadline_exceeded",
    "budget_exhausted",
    "unknown_outcome",
]
WorkerState = Literal["idle", "busy", "dead", "stopped"]
RecoveryKind = Literal[
    "worker.dead",
    "task.recovered",
    "task.unknown_outcome",
    "task.deadline",
    "task.failed_on_recovery",
    "task.cancelled_on_recovery",
    "task.retry_scheduled",
]


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Principal(StrictModel):
    """Identity derived from an X-API-Key credential. The only source of tenant scope."""

    tenant_id: str = Field(pattern=TENANT_PATTERN, examples=["learning-lab"])
    caller_id: str = Field(pattern=IDENT_PATTERN, examples=["engineer-a"])
    role: Role


class TaskCreate(StrictModel):
    """Submit a pipeline of idempotent steps. The plan is fixed when the task is accepted."""

    job_type: Literal["pipeline"] = Field(examples=["pipeline"])
    purpose: str = Field(min_length=3, max_length=200, examples=["Index the weekly release notes"])
    steps: int = Field(default=3, ge=1, le=6, description="Compute steps, each writes one ledger effect.")
    step_ms: int = Field(default=400, ge=50, le=2000, description="Simulated work per step.")
    transient_failures: int = Field(
        default=0, ge=0, le=2,
        description="The first step fails this many times, one per attempt, before it succeeds.",
    )
    notify: bool = Field(default=False, description="Add a final notify step with an external side effect.")
    drop_ack: bool = Field(
        default=False,
        description="Testing fault: the worker delivers the notify but drops its acknowledgement. "
        "The task then ends as unknown_outcome, never as a guessed success.",
    )
    deadline_ms: int = Field(default=30000, ge=500, le=120000, examples=[30000])
    budget_units: int = Field(default=10, ge=1, le=100, examples=[10])
    max_attempts: int = Field(default=3, ge=1, le=5, examples=[3])
    priority: int = Field(default=0, ge=0, le=9, examples=[0])
    correlation_id: str = Field(default="req-local-0001", pattern=IDENT_PATTERN, examples=["req-local-0001"])

    @model_validator(mode="after")
    def drop_ack_needs_notify(self) -> "TaskCreate":
        if self.drop_ack and not self.notify:
            raise ValueError("drop_ack requires notify=true")
        return self

    def steps_total(self) -> int:
        return self.steps + (1 if self.notify else 0)


class TaskView(StrictModel):
    id: str
    tenant_id: str
    caller_id: str
    job_type: str
    purpose: str
    status: TaskStatus
    priority: int
    attempt: int
    max_attempts: int
    budget_units: int
    steps_total: int
    steps_done: int
    plan: dict
    deadline_at: datetime
    available_at: datetime
    lease_owner: str | None
    lease_expires_at: datetime | None
    external_pending: bool
    error_code: str | None
    error_category: str | None
    result: dict | None
    correlation_id: str
    created_at: datetime
    updated_at: datetime
    finished_at: datetime | None


class StepView(StrictModel):
    step_index: int
    kind: Literal["compute", "notify"]
    worker_id: str
    attempt: int
    created_at: datetime


class TaskEventView(StrictModel):
    id: int
    span: str
    worker_id: str | None
    attempt: int
    outcome: str
    duration_ms: int
    correlation_id: str
    attributes: dict
    at: datetime


class WorkerView(StrictModel):
    worker_id: str
    role: str
    host: str
    pid: int
    state: WorkerState
    current_task_id: str | None
    current_task_visible: bool
    heartbeat_age_ms: int
    completed_count: int
    recovered_count: int


class InFlightView(StrictModel):
    task_id: str
    tenant_id: str
    job_type: str
    status: str
    lease_owner: str
    attempt: int
    steps_done: int
    steps_total: int
    lease_expires_at: datetime | None


class QueueItemView(StrictModel):
    task_id: str
    tenant_id: str
    priority: int
    attempt: int
    available_at: datetime


class RecoveryView(StrictModel):
    id: int
    task_id: str | None
    worker_id: str | None
    kind: str
    outcome: str
    detail: dict
    at: datetime


class RuntimeSnapshot(StrictModel):
    contract: str = CONTRACT_VERSION
    server_time: datetime
    queue_depth: int
    in_flight_count: int
    counts_by_status: dict[str, int]
    workers: list[WorkerView]
    queued: list[QueueItemView]
    in_flight: list[InFlightView]
    recoveries: list[RecoveryView]


class AuditView(StrictModel):
    id: int
    actor: str
    action: str
    resource: str
    policy_version: str
    outcome: str
    request_id: str
    at: datetime


class JobTypeView(StrictModel):
    job_type: str
    description: str
    cost_per_step_units: int
    fields: dict[str, str]


class TaxonomyEntry(StrictModel):
    category: str
    retryable: bool
    http_status: int
    meaning: str


class SourceView(StrictModel):
    module: str
    path: str
    source: str


class ErrorBody(StrictModel):
    code: str
    message: str


class ErrorResponse(StrictModel):
    error: ErrorBody
    request_id: str


class RuntimeMetricsView(StrictModel):
    tenant_id: str
    tasks_total: int
    counts_by_status: dict[str, int]
    completed_last_minute: int
    latency_ms: dict[str, float | None]
    steps_committed_total: int
    average_attempts: float | None
