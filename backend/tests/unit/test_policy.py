import pytest

from app.contracts import Principal
from app.errors import DomainError
from app.policy import authorize, budget_allows, retry_backoff_seconds

OPERATOR = Principal(tenant_id="learning-lab", caller_id="eng", role="operator")
VIEWER = Principal(tenant_id="learning-lab", caller_id="aud", role="viewer")


@pytest.mark.parametrize("action", ["read", "submit", "cancel"])
def test_operator_may_read_submit_and_cancel(action):
    authorize(OPERATOR, action)


def test_viewer_may_only_read():
    authorize(VIEWER, "read")
    for action in ("submit", "cancel"):
        with pytest.raises(DomainError) as caught:
            authorize(VIEWER, action)
        assert caught.value.code == "FORBIDDEN_ROLE"


def test_unknown_role_is_denied_by_default():
    stranger = Principal.model_construct(tenant_id="learning-lab", caller_id="x", role="admin")
    with pytest.raises(DomainError):
        authorize(stranger, "read")


def test_backoff_doubles_and_respects_the_cap():
    assert retry_backoff_seconds(1, 0.5, 4.0) == 0.5
    assert retry_backoff_seconds(2, 0.5, 4.0) == 1.0
    assert retry_backoff_seconds(3, 0.5, 4.0) == 2.0
    assert retry_backoff_seconds(10, 0.5, 4.0) == 4.0


def test_budget_boundary_is_exact():
    assert budget_allows(0, 1) is True
    assert budget_allows(2, 3) is True
    assert budget_allows(3, 3) is False
