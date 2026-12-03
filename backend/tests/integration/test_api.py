"""API contract, authorization, tenant isolation and read models against a real database."""

import pytest

from tests.conftest import OPERATOR_KEY, PARTNER_KEY, VIEWER_KEY

pytestmark = pytest.mark.db


def _body(**overrides):
    body = {"job_type": "pipeline", "purpose": "Contract test run", "steps": 2, "step_ms": 50,
            "budget_units": 5, "max_attempts": 2, "deadline_ms": 30000, "correlation_id": "req-api-1"}
    body.update(overrides)
    return body


def _headers(key, idem=None):
    headers = {"X-API-Key": key}
    if idem:
        headers["Idempotency-Key"] = idem
    return headers


async def test_missing_or_unknown_key_returns_401_envelope(client):
    response = await client.get("/api/v1/session")
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "AUTHENTICATION_REQUIRED"
    assert (await client.get("/api/v1/session", headers={"X-API-Key": "nope-" * 8})).status_code == 401


async def test_viewer_cannot_submit_or_cancel(client):
    response = await client.post("/api/v1/tasks", json=_body(), headers=_headers(VIEWER_KEY, "v-1"))
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "FORBIDDEN_ROLE"


async def test_submit_returns_201_then_200_on_replay(client):
    first = await client.post("/api/v1/tasks", json=_body(), headers=_headers(OPERATOR_KEY, "replay-1"))
    again = await client.post("/api/v1/tasks", json=_body(), headers=_headers(OPERATOR_KEY, "replay-1"))
    assert first.status_code == 201
    assert again.status_code == 200
    assert first.json()["id"] == again.json()["id"]
    assert first.json()["plan"]["steps"] == 2


async def test_same_key_with_changed_body_returns_409(client):
    await client.post("/api/v1/tasks", json=_body(), headers=_headers(OPERATOR_KEY, "replay-2"))
    response = await client.post("/api/v1/tasks", json=_body(steps=3), headers=_headers(OPERATOR_KEY, "replay-2"))
    assert response.status_code == 409


async def test_missing_idempotency_key_is_rejected(client):
    response = await client.post("/api/v1/tasks", json=_body(), headers=_headers(OPERATOR_KEY))
    assert response.status_code == 422


async def test_tenant_in_the_body_is_rejected_not_trusted(client):
    response = await client.post("/api/v1/tasks", json=_body(tenant_id="partner-team"),
                                 headers=_headers(OPERATOR_KEY, "spoof-1"))
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "VALIDATION_FAILED"


async def test_budget_below_the_step_count_is_refused_before_queueing(client):
    response = await client.post("/api/v1/tasks", json=_body(steps=4, budget_units=2),
                                 headers=_headers(OPERATOR_KEY, "budget-1"))
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "BUDGET_INSUFFICIENT"


async def test_cross_tenant_read_and_cancel_are_not_found(client):
    created = await client.post("/api/v1/tasks", json=_body(), headers=_headers(OPERATOR_KEY, "iso-1"))
    task_id = created.json()["id"]
    partner = {"X-API-Key": PARTNER_KEY}
    assert (await client.get(f"/api/v1/tasks/{task_id}", headers=partner)).status_code == 404
    assert (await client.post(f"/api/v1/tasks/{task_id}/cancel", headers=partner)).status_code == 404


async def test_steps_events_and_cancel_for_own_task(client):
    created = await client.post("/api/v1/tasks", json=_body(), headers=_headers(OPERATOR_KEY, "own-1"))
    task_id = created.json()["id"]
    steps = await client.get(f"/api/v1/tasks/{task_id}/steps", headers={"X-API-Key": OPERATOR_KEY})
    events = await client.get(f"/api/v1/tasks/{task_id}/events", headers={"X-API-Key": OPERATOR_KEY})
    cancelled = await client.post(f"/api/v1/tasks/{task_id}/cancel", headers={"X-API-Key": OPERATOR_KEY})
    assert steps.status_code == 200 and steps.json() == []
    assert events.status_code == 200 and events.json()[0]["span"] == "queue.enqueue"
    assert cancelled.json()["status"] == "cancelled"


async def test_snapshot_masks_other_tenants_and_hides_foreign_worker_tasks(client):
    await client.post("/api/v1/tasks", json=_body(), headers=_headers(OPERATOR_KEY, "snap-1"))
    own = (await client.get("/api/v1/runtime/snapshot", headers={"X-API-Key": OPERATOR_KEY})).json()
    partner = (await client.get("/api/v1/runtime/snapshot", headers={"X-API-Key": PARTNER_KEY})).json()
    assert own["queue_depth"] >= 1
    assert len(own["queued"]) == 1
    assert partner["queued"] == []
    assert all(w["current_task_id"] is None for w in partner["workers"])


async def test_metrics_endpoint_exposes_queue_gauges_as_text(client):
    response = await client.get("/metrics")
    assert response.status_code == 200
    assert "p30_queue_depth" in response.text
    assert "p30_workers_alive" in response.text


async def test_audit_records_the_submission_for_the_tenant(client):
    await client.post("/api/v1/tasks", json=_body(), headers=_headers(OPERATOR_KEY, "audit-1"))
    audit = (await client.get("/api/v1/audit", headers={"X-API-Key": OPERATOR_KEY})).json()
    assert any(item["action"] == "task.submit" and item["actor"] == "engineer-a" for item in audit)
    assert all(item["action"] != "task.submit" for item in
               (await client.get("/api/v1/audit", headers={"X-API-Key": PARTNER_KEY})).json())


async def test_openapi_operations_have_summaries_and_tags(client):
    spec = (await client.get("/openapi.json")).json()
    assert spec["info"]["title"].startswith("P30")
    for path, item in spec["paths"].items():
        for method, operation in item.items():
            assert operation.get("summary"), f"{method} {path} has no summary"
            assert operation.get("tags"), f"{method} {path} has no tag"


async def test_knowledge_source_allowlist_is_enforced_over_http(client):
    ok = await client.get("/api/v1/knowledge/source/lifecycle", headers={"X-API-Key": VIEWER_KEY})
    denied = await client.get("/api/v1/knowledge/source/settings", headers={"X-API-Key": VIEWER_KEY})
    assert ok.status_code == 200 and "TRANSITIONS" in ok.json()["source"]
    assert denied.status_code == 404
