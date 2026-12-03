"""Domain errors and the normalised error taxonomy shared by the API and the worker records."""

class DomainError(Exception):
    """A rejection with an HTTP status and a stable code. Raised inside services, rendered by the API."""

    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message


# category -> (retryable, http status, meaning)
ERROR_TAXONOMY: dict[str, tuple[bool, int, str]] = {
    "validation": (False, 422, "The request or plan is malformed or cannot be satisfied as sent."),
    "authentication": (False, 401, "The API key is missing or unknown."),
    "authorization": (False, 403, "The caller's role does not allow this operation."),
    "conflict": (False, 409, "The task state does not allow this change, or a key was reused."),
    "budget": (False, 402, "The plan spent its declared budget before it finished."),
    "dependency_timeout": (True, 504, "A worker lease or deadline lapsed. Safe to retry with backoff."),
    "rate_limit": (True, 429, "Too many requests. Retry after the indicated delay."),
    "unknown_remote_outcome": (False, 502, "A remote side effect started and its result is unknown. Not retried."),
    "internal": (False, 500, "An unexpected failure. See server logs using request_id."),
}

# Task-level error code -> taxonomy category. Only dependency_timeout is retried automatically.
TASK_ERROR_CODES: dict[str, str] = {
    "TRANSIENT_STEP_FAILURE": "dependency_timeout",
    "LEASE_EXPIRED": "dependency_timeout",
    "DEADLINE_EXCEEDED": "dependency_timeout",
    "RETRIES_EXHAUSTED": "dependency_timeout",
    "BUDGET_EXHAUSTED": "budget",
    "CANCELLED": "conflict",
    "UNKNOWN_OUTCOME": "unknown_remote_outcome",
}
