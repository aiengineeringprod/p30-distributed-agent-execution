from app.queue.recover import decide_recovery


def test_cancel_request_wins_over_everything():
    assert decide_recovery("cancel_requested", True, True, 1, 3) == (
        "cancelled", "CANCELLED", "task.cancelled_on_recovery")


def test_possible_remote_side_effect_is_never_retried():
    assert decide_recovery("running", True, False, 1, 3) == (
        "unknown_outcome", "UNKNOWN_OUTCOME", "task.unknown_outcome")


def test_passed_deadline_ends_the_task_instead_of_retrying():
    assert decide_recovery("running", False, True, 1, 3)[0] == "deadline_exceeded"


def test_attempts_left_means_requeue_and_resume():
    assert decide_recovery("running", False, False, 1, 3) == ("queued", "LEASE_EXPIRED", "task.recovered")
    assert decide_recovery("running", False, False, 2, 3)[0] == "queued"


def test_last_attempt_fails_at_the_exact_boundary():
    assert decide_recovery("running", False, False, 3, 3) == (
        "failed", "RETRIES_EXHAUSTED", "task.failed_on_recovery")
