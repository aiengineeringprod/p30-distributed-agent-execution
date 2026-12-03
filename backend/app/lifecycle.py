"""Task state machine. Every status write is checked against this edge list before it is issued."""

from .errors import DomainError

TRANSITIONS: dict[str, frozenset[str]] = {
    "queued": frozenset({"running", "cancelled"}),
    "running": frozenset({
        "succeeded", "failed", "queued", "cancel_requested", "cancelled",
        "deadline_exceeded", "budget_exhausted", "unknown_outcome",
    }),
    "cancel_requested": frozenset({"cancelled", "failed", "unknown_outcome", "deadline_exceeded"}),
    "succeeded": frozenset(),
    "failed": frozenset(),
    "cancelled": frozenset(),
    "deadline_exceeded": frozenset(),
    "budget_exhausted": frozenset(),
    "unknown_outcome": frozenset(),
}

ACTIVE: frozenset[str] = frozenset({"running", "cancel_requested"})


def can_transition(current: str, target: str) -> bool:
    return target in TRANSITIONS.get(current, frozenset())


def assert_transition(current: str, target: str) -> None:
    if not can_transition(current, target):
        raise DomainError(409, "INVALID_TRANSITION", f"Task cannot move from {current} to {target}")
