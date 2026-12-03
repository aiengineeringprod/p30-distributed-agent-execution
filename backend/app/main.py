"""FastAPI application: routes, authentication, error envelope, operations endpoints.

All routes live under /api/v1 except health, metrics and the OpenAPI pages. Every operation needs
X-API-Key except health and metrics. POST /api/v1/tasks requires Idempotency-Key.
"""

import logging
from contextlib import asynccontextmanager
from typing import Annotated, Any
from uuid import uuid4

from fastapi import FastAPI, Header, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import SQLAlchemyError

from .auth import Identity
from .config import Settings
from .contracts import (
    CONTRACT_VERSION,
    AuditView,
    ErrorResponse,
    InFlightView,
    JobTypeView,
    Principal,
    QueueItemView,
    RecoveryView,
    RuntimeMetricsView,
    RuntimeSnapshot,
    SourceView,
    StepView,
    TaskCreate,
    TaskEventView,
    TaskView,
    TaxonomyEntry,
    WorkerView,
)
from .db import create_engine
from .errors import ERROR_TAXONOMY, DomainError
from .jobs import JOB_TYPES
from .knowledge import read_source
from .policy import authorize
from .queue.cancel import request_cancel
from .queue.enqueue import enqueue
from .queue.rows import task_view
from .store import Store
from .telemetry import configure_tracing

logger = logging.getLogger("p30")
IdempotencyKey = Annotated[
    str,
    Header(
        alias="Idempotency-Key",
        min_length=1,
        max_length=128,
        pattern=r"^[\w.-]+$",
        description="Required for POST. A replay with the same body returns the original task.",
    ),
]
DESCRIPTION = (
    "Submit pipelines of idempotent steps to a PostgreSQL-backed queue. Worker processes claim tasks with "
    "FOR UPDATE SKIP LOCKED under leases, heartbeat while they run, and record every step with a fenced "
    "transaction. A sweeper recovers tasks from dead workers: retries when safe, and unknown_outcome when a "
    "remote side effect may already have happened. All operations except health and metrics require "
    "X-API-Key. POST /api/v1/tasks requires Idempotency-Key."
)


def build_snapshot(raw: dict[str, Any], tenant: str, dead_after: float) -> RuntimeSnapshot:
    workers = []
    for worker in raw["workers"]:
        own = worker.get("current_tenant") == tenant
        view = {k: v for k, v in worker.items() if k not in ("current_tenant",)}
        view["current_task_id"] = view["current_task_id"] if own else None
        view["current_task_visible"] = own
        workers.append(WorkerView.model_validate(view))
    in_flight = [InFlightView.model_validate(r) for r in raw["in_flight"]]
    return RuntimeSnapshot(
        server_time=raw["server_time"],
        queue_depth=raw["queue_depth"],
        in_flight_count=raw["in_flight_count"],
        counts_by_status=raw["counts_by_status"],
        workers=workers,
        queued=[QueueItemView.model_validate(r) for r in raw["queued"]],
        in_flight=in_flight,
        recoveries=[RecoveryView.model_validate(r) for r in raw["recoveries"]],
    )


def create_app(settings: Settings | None = None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        configured = settings or Settings.from_env()
        configured.require_keys()
        app.state.settings = configured
        app.state.engine = create_engine(configured.database_url)
        app.state.store = Store(app.state.engine)
        tracing = configure_tracing()
        try:
            yield
        finally:
            await app.state.engine.dispose()
            if tracing:
                tracing.shutdown()

    app = FastAPI(
        title="P30 | Distributed Agent Execution",
        version="1.0.0",
        description=DESCRIPTION,
        lifespan=lifespan,
        responses={code: {"model": ErrorResponse} for code in (401, 403, 404, 409, 422, 500)},
        swagger_ui_parameters={"persistAuthorization": False},
        openapi_tags=[
            {"name": "Tasks", "description": "Submit, read, list, inspect and cancel tasks."},
            {"name": "Runtime", "description": "Queue, worker, lease and recovery read models."},
            {"name": "Contracts", "description": "Job allowlist, error taxonomy."},
            {"name": "Governance", "description": "Audit trail for the caller's tenant."},
            {"name": "Knowledge", "description": "Allowlisted source modules for the learning UI."},
            {"name": "Session", "description": "Authenticated identity."},
            {"name": "Operations", "description": "Health, readiness and Prometheus metrics."},
        ],
    )

    @app.middleware("http")
    async def correlation(request: Request, call_next):
        request.state.request_id = str(uuid4())
        response = await call_next(request)
        response.headers["X-Request-ID"] = request.state.request_id
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Cache-Control"] = "no-store"
        return response

    def error_response(request: Request, status: int, code: str, message: str) -> JSONResponse:
        return JSONResponse(
            status_code=status,
            content={
                "error": {"code": code, "message": message},
                "request_id": getattr(request.state, "request_id", str(uuid4())),
            },
        )

    @app.exception_handler(DomainError)
    async def domain_error(request: Request, exc: DomainError):
        logger.warning("request_rejected code=%s request_id=%s", exc.code, request.state.request_id)
        return error_response(request, exc.status, exc.code, exc.message)

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError):
        # Field names only: payload content is user data and is never echoed.
        fields = ", ".join(".".join(map(str, error["loc"])) for error in exc.errors())
        return error_response(request, 422, "VALIDATION_FAILED", f"Invalid fields: {fields}")

    @app.exception_handler(SQLAlchemyError)
    async def database_error(request: Request, exc: SQLAlchemyError):
        logger.error("database_error type=%s request_id=%s", type(exc).__name__, request.state.request_id)
        return error_response(request, 500, "INTERNAL_FAILURE", "See server logs using request_id")

    @app.exception_handler(Exception)
    async def internal_error(request: Request, exc: Exception):
        logger.error("request_failed type=%s request_id=%s", type(exc).__name__, request.state.request_id)
        return error_response(request, 500, "INTERNAL_FAILURE", "See server logs using request_id")

    @app.get("/health/live", tags=["Operations"], summary="Process liveness")
    async def live() -> dict[str, str]:
        return {"status": "alive", "contract": CONTRACT_VERSION}

    @app.get("/health/ready", tags=["Operations"], summary="Database readiness")
    async def ready(request: Request) -> dict[str, str]:
        try:
            await request.app.state.store.ping()
        except (SQLAlchemyError, OSError, TimeoutError) as exc:
            logger.error("readiness_failed type=%s", type(exc).__name__)
            raise DomainError(503, "DATABASE_UNAVAILABLE", "Database is not ready") from exc
        return {"status": "ready"}

    @app.get(
        "/metrics",
        tags=["Operations"],
        summary="Prometheus text metrics read from PostgreSQL",
        description="Queue depth, in-flight tasks, live workers, recovery events and task counts by status. "
        "Read at scrape time, so the numbers describe every worker process.",
        response_class=Response,
    )
    async def metrics(request: Request) -> Response:
        g = await request.app.state.store.gauges()
        lines = [
            "# HELP p30_queue_depth Tasks waiting in the queue",
            "# TYPE p30_queue_depth gauge",
            f"p30_queue_depth {g['queue_depth']}",
            "# HELP p30_in_flight Tasks held under a lease",
            "# TYPE p30_in_flight gauge",
            f"p30_in_flight {g['in_flight']}",
            "# HELP p30_workers_alive Worker processes with a fresh heartbeat",
            "# TYPE p30_workers_alive gauge",
            f"p30_workers_alive {g['workers_alive']}",
            "# HELP p30_recovery_events_total Recovery decisions recorded since the schema was created",
            "# TYPE p30_recovery_events_total counter",
            f"p30_recovery_events_total {g['recovery_events']}",
            "# HELP p30_tasks Tasks by status",
            "# TYPE p30_tasks gauge",
            *[f'p30_tasks{{status="{s}"}} {n}' for s, n in sorted(g["tasks_by_status"].items())],
        ]
        return Response("\n".join(lines) + "\n", media_type="text/plain; version=0.0.4")

    @app.get("/api/v1/session", tags=["Session"], summary="Authenticated identity", response_model=Principal)
    async def session(principal: Identity) -> Principal:
        return principal

    @app.get(
        "/api/v1/job-types",
        response_model=list[JobTypeView],
        tags=["Contracts"],
        summary="Job allowlist with step costs and accepted fields",
        description="Deny by default: a job type that is not listed here cannot be submitted.",
    )
    async def job_types(principal: Identity) -> list[JobTypeView]:
        return [
            JobTypeView(job_type=name, description=spec["description"],
                        cost_per_step_units=spec["cost_per_step_units"], fields=spec["fields"])
            for name, spec in JOB_TYPES.items()
        ]

    @app.get("/api/v1/taxonomy", response_model=list[TaxonomyEntry], tags=["Contracts"],
             summary="Normalised error taxonomy")
    async def taxonomy(principal: Identity) -> list[TaxonomyEntry]:
        return [TaxonomyEntry(category=c, retryable=r, http_status=s, meaning=m)
                for c, (r, s, m) in ERROR_TAXONOMY.items()]

    @app.post(
        "/api/v1/tasks",
        response_model=TaskView,
        status_code=201,
        tags=["Tasks"],
        summary="Submit a pipeline task",
        description=(
            "Queues a pipeline for the caller's tenant. Tenant and caller come from the API key; the body "
            "cannot set them. Returns 201 for a new task and 200 with the original task when the same "
            "Idempotency-Key and body are replayed. A different body under the same key returns 409. A budget "
            "below the number of steps returns 422 before anything is queued."
        ),
        responses={200: {"model": TaskView}},
    )
    async def submit(
        body: TaskCreate,
        principal: Identity,
        idempotency_key: IdempotencyKey,
        request: Request,
        response: Response,
    ) -> TaskView:
        authorize(principal, "submit")
        row, created = await enqueue(
            request.app.state.engine, principal, body, idempotency_key, request.state.request_id
        )
        response.status_code = 201 if created else 200
        return TaskView.model_validate(task_view(row))

    @app.get("/api/v1/tasks", response_model=list[TaskView], tags=["Tasks"], summary="List the tenant's tasks")
    async def list_tasks(
        principal: Identity,
        request: Request,
        status: Annotated[str | None, Query(max_length=40)] = None,
        limit: Annotated[int, Query(ge=1, le=100)] = 20,
    ) -> list[TaskView]:
        authorize(principal, "read")
        rows = await request.app.state.store.list_tasks(principal.tenant_id, status, limit)
        return [TaskView.model_validate(task_view(r)) for r in rows]

    @app.get(
        "/api/v1/tasks/{task_id}",
        response_model=TaskView,
        tags=["Tasks"],
        summary="Read one task",
        responses={404: {"model": ErrorResponse}},
    )
    async def get_task(task_id: str, principal: Identity, request: Request) -> TaskView:
        authorize(principal, "read")
        row = await request.app.state.store.get_task(principal.tenant_id, task_id)
        if row is None:
            raise DomainError(404, "TASK_NOT_FOUND", "The task does not exist for this tenant")
        return TaskView.model_validate(task_view(row))

    @app.get(
        "/api/v1/tasks/{task_id}/steps",
        response_model=list[StepView],
        tags=["Tasks"],
        summary="Committed steps for one task",
        description="One row per step. A step appears once, however many attempts it took.",
        responses={404: {"model": ErrorResponse}},
    )
    async def steps(task_id: str, principal: Identity, request: Request) -> list[StepView]:
        authorize(principal, "read")
        if await request.app.state.store.get_task(principal.tenant_id, task_id) is None:
            raise DomainError(404, "TASK_NOT_FOUND", "The task does not exist for this tenant")
        rows = await request.app.state.store.list_steps(principal.tenant_id, task_id)
        return [StepView.model_validate(r) for r in rows]

    @app.get(
        "/api/v1/tasks/{task_id}/events",
        response_model=list[TaskEventView],
        tags=["Tasks"],
        summary="Trace events for one task",
        description="Ordered span records with identifiers and states only.",
        responses={404: {"model": ErrorResponse}},
    )
    async def events(task_id: str, principal: Identity, request: Request) -> list[TaskEventView]:
        authorize(principal, "read")
        if await request.app.state.store.get_task(principal.tenant_id, task_id) is None:
            raise DomainError(404, "TASK_NOT_FOUND", "The task does not exist for this tenant")
        rows = await request.app.state.store.list_events(principal.tenant_id, task_id)
        return [TaskEventView.model_validate(r) for r in rows]

    @app.post(
        "/api/v1/tasks/{task_id}/cancel",
        response_model=TaskView,
        tags=["Tasks"],
        summary="Cancel a queued or running task",
        description="A queued task is cancelled at once. A running task receives cancel_requested and stops "
        "at its next step boundary. Other tenants' tasks return 404.",
        responses={404: {"model": ErrorResponse}},
    )
    async def cancel(task_id: str, principal: Identity, request: Request) -> TaskView:
        authorize(principal, "cancel")
        row = await request_cancel(request.app.state.engine, principal, task_id, request.state.request_id)
        if row is None:
            raise DomainError(404, "TASK_NOT_FOUND", "The task does not exist for this tenant")
        return TaskView.model_validate(task_view(row))

    @app.get(
        "/api/v1/runtime/snapshot",
        response_model=RuntimeSnapshot,
        tags=["Runtime"],
        summary="Queue, in-flight tasks, workers and recent recoveries",
        description="Live view for the Runtime Map. Other tenants' task identities and workers' current task "
        "ids are masked. Queue depth is an aggregate.",
    )
    async def snapshot(principal: Identity, request: Request) -> RuntimeSnapshot:
        authorize(principal, "read")
        settings: Settings = request.app.state.settings
        raw = await request.app.state.store.snapshot(principal.tenant_id, settings.dead_after_seconds)
        return build_snapshot(raw, principal.tenant_id, settings.dead_after_seconds)

    @app.get(
        "/api/v1/runtime/recoveries",
        response_model=list[RecoveryView],
        tags=["Runtime"],
        summary="Recovery decisions for the tenant and the platform",
        description="Worker deaths, reclaimed leases, retries and unknown outcomes, newest first.",
    )
    async def recoveries(
        principal: Identity, request: Request, limit: Annotated[int, Query(ge=1, le=200)] = 50
    ) -> list[RecoveryView]:
        authorize(principal, "read")
        rows = await request.app.state.store.list_recoveries(principal.tenant_id, limit)
        return [RecoveryView.model_validate(r) for r in rows]

    @app.get(
        "/api/v1/runtime/metrics",
        response_model=RuntimeMetricsView,
        tags=["Runtime"],
        summary="Tenant latency percentiles, throughput and step counts",
    )
    async def runtime_metrics(principal: Identity, request: Request) -> RuntimeMetricsView:
        authorize(principal, "read")
        return RuntimeMetricsView.model_validate(await request.app.state.store.metrics(principal.tenant_id))

    @app.get("/api/v1/audit", response_model=list[AuditView], tags=["Governance"],
             summary="Audit events for the caller's tenant")
    async def audit(principal: Identity, request: Request,
                    limit: Annotated[int, Query(ge=1, le=200)] = 50) -> list[AuditView]:
        authorize(principal, "read")
        rows = await request.app.state.store.list_audit(principal.tenant_id, limit)
        return [AuditView.model_validate(r) for r in rows]

    @app.get(
        "/api/v1/knowledge/source/{module}",
        response_model=SourceView,
        tags=["Knowledge"],
        summary="Read one allowlisted source module",
        description="Only modules on the allowlist are served. Configuration and keys are never exposed.",
    )
    async def source(module: str, principal: Identity) -> SourceView:
        path, text = read_source(module)
        return SourceView(module=module, path=path, source=text)

    return app


app = create_app()
