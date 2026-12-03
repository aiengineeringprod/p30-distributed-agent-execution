import pytest
from pydantic import ValidationError

from app.contracts import Principal, TaskCreate
from tests.helpers import task_body


def test_valid_default_body_has_three_compute_steps():
    body = task_body()
    assert body.steps_total() == 3
    assert body.notify is False


def test_notify_adds_one_step_to_the_plan():
    assert task_body(notify=True).steps_total() == 4


@pytest.mark.parametrize("field,value", [("steps", 0), ("steps", 7), ("step_ms", 49), ("step_ms", 2001),
                                         ("transient_failures", 3), ("budget_units", 0), ("priority", 10)])
def test_bounds_are_enforced_at_both_edges(field, value):
    with pytest.raises(ValidationError):
        task_body(**{field: value})


@pytest.mark.parametrize("field,value", [("steps", 1), ("steps", 6), ("step_ms", 50), ("step_ms", 2000),
                                         ("transient_failures", 2), ("budget_units", 100), ("priority", 9)])
def test_bounds_accept_their_limits(field, value):
    assert getattr(task_body(**{field: value}), field) == value


def test_tenant_identity_cannot_be_set_from_the_body():
    with pytest.raises(ValidationError):
        TaskCreate(job_type="pipeline", purpose="Try to spoof", tenant_id="partner-team")


def test_drop_ack_requires_a_notify_step():
    with pytest.raises(ValidationError):
        task_body(drop_ack=True, notify=False)
    assert task_body(drop_ack=True, notify=True).drop_ack is True


def test_principal_tenant_pattern_rejects_uppercase():
    with pytest.raises(ValidationError):
        Principal(tenant_id="Learning_Lab", caller_id="a", role="viewer")
