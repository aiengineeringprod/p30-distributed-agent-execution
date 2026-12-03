"""Deny-by-default authorisation and the deterministic retry and backoff rules."""

from .contracts import Principal
from .errors import DomainError

READ_ACTIONS = frozenset({"read"})
WRITE_ACTIONS = frozenset({"submit", "cancel"})
ROLE_GRANTS: dict[str, frozenset[str]] = {
    "viewer": READ_ACTIONS,
    "operator": READ_ACTIONS | WRITE_ACTIONS,
}


def authorize(principal: Principal, action: str) -> None:
    """Final enforcement point. Unknown roles and actions are denied."""
    if action not in ROLE_GRANTS.get(principal.role, frozenset()):
        raise DomainError(403, "FORBIDDEN_ROLE", f"The {principal.role} role cannot {action}")


def retry_backoff_seconds(attempt: int, base: float, cap: float) -> float:
    """Exponential backoff, bounded by the cap. attempt is the attempt that just failed (1-based)."""
    return min(cap, base * (2 ** max(attempt - 1, 0)))


def budget_allows(step_index: int, budget_units: int) -> bool:
    """Each step costs one unit. Step N (0-based) needs N+1 units in total."""
    return step_index + 1 <= budget_units
