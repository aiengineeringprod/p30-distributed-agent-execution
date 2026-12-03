from app.jobs.pipeline import PipelinePlan, complete_effect_key, notify_effect_key, step_effect_key


def plan(**overrides):
    base = {"steps": 3, "step_ms": 50, "transient_failures": 0, "notify": False, "drop_ack": False}
    base.update(overrides)
    return PipelinePlan.from_payload(base)


def test_total_counts_the_notify_step_only_when_requested():
    assert plan().total == 3
    assert plan(notify=True).total == 4


def test_kind_switches_to_notify_exactly_after_the_compute_steps():
    p = plan(notify=True)
    assert [p.kind_of(i) for i in range(4)] == ["compute", "compute", "compute", "notify"]


def test_effect_keys_are_unique_per_task_and_step():
    assert step_effect_key("t1", 0) != step_effect_key("t1", 1)
    assert step_effect_key("t1", 0) != step_effect_key("t2", 0)
    assert notify_effect_key("t1") != complete_effect_key("t1")
