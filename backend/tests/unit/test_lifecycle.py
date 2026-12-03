import pytest

from app.errors import DomainError
from app.lifecycle import ACTIVE, TRANSITIONS, assert_transition, can_transition


@pytest.mark.parametrize("current,target", [
    ("queued", "running"), ("running", "succeeded"), ("running", "queued"),
    ("running", "cancel_requested"), ("cancel_requested", "cancelled"), ("running", "unknown_outcome"),
])
def test_legal_edges_are_allowed(current, target):
    assert can_transition(current, target)
    assert_transition(current, target)


@pytest.mark.parametrize("current,target", [
    ("succeeded", "running"), ("cancelled", "queued"), ("queued", "succeeded"),
    ("unknown_outcome", "queued"), ("queued", "cancel_requested"),
])
def test_illegal_edges_raise_conflict(current, target):
    with pytest.raises(DomainError) as caught:
        assert_transition(current, target)
    assert caught.value.code == "INVALID_TRANSITION"
    assert caught.value.status == 409


def test_terminal_states_have_no_outgoing_edges():
    for state, targets in TRANSITIONS.items():
        if state not in ACTIVE and state != "queued":
            assert targets == frozenset(), state
