"""Replays fixtures/scenarios.json and runs a small load test against a running P30 API.

Usage: P30_OPERATOR_KEY=... python eval/bench.py [--api http://127.0.0.1:8230] [--tasks 30]
Writes eval/results.json. Latency is measured from submission to the terminal status seen by the
client, so it includes polling granularity (0.1 s). The workload is declared in the output.
"""

import argparse
import json
import os
import statistics
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TERMINAL = {"succeeded", "failed", "cancelled", "deadline_exceeded", "budget_exhausted", "unknown_outcome"}


def call(api, key, method, path, body=None, idem=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(api + path, method=method, data=data)
    req.add_header("X-API-Key", key)
    req.add_header("Content-Type", "application/json")
    if idem:
        req.add_header("Idempotency-Key", idem)
    try:
        with urllib.request.urlopen(req, timeout=30) as response:
            return response.status, json.loads(response.read() or b"null")
    except urllib.error.HTTPError as error:
        return error.code, json.loads(error.read() or b"null")


def wait_terminal(api, key, task_id, timeout=60.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        _, task = call(api, key, "GET", f"/api/v1/tasks/{task_id}")
        if task["status"] in TERMINAL:
            return task
        time.sleep(0.1)
    raise TimeoutError(task_id)


def percentile(values, pct):
    ordered = sorted(values)
    index = min(len(ordered) - 1, max(0, round(pct / 100 * (len(ordered) - 1))))
    return round(ordered[index], 1)


def replay(api, key):
    scenarios = json.loads((ROOT / "fixtures" / "scenarios.json").read_text())["scenarios"]
    results = []
    for scenario in scenarios:
        status, body = call(api, key, "POST", "/api/v1/tasks", scenario["body"], idem=f"bench-{scenario['name']}-{uuid.uuid4().hex[:8]}")
        expect = scenario["expect"]
        if "http_status" in expect:
            passed = status == expect["http_status"] and body["error"]["code"] == expect["error_code"]
            observed = {"http_status": status, "error_code": body["error"]["code"]}
        else:
            task = wait_terminal(api, key, body["id"])
            passed = all(task.get(k) == v for k, v in expect.items() if k != "error_code") and (
                "error_code" not in expect or task["error_code"] == expect["error_code"])
            observed = {k: task.get(k) for k in expect}
        results.append({"name": scenario["name"], "passed": passed, "expected": expect, "observed": observed})
    return results


def load(api, key, count):
    """Submit all tasks, then poll each to a terminal status. Wall-clock throughput covers the whole batch."""
    batch_started = time.monotonic()
    submitted, rejected = [], 0
    for index in range(count):
        body = {"job_type": "pipeline", "purpose": f"Load run {index}", "steps": 2, "step_ms": 50,
                "budget_units": 3, "max_attempts": 2}
        started = time.monotonic()
        status, task = call(api, key, "POST", "/api/v1/tasks", body, idem=f"load-{uuid.uuid4().hex[:12]}")
        if status == 201:
            submitted.append((started, task["id"]))
        else:
            rejected += 1
    latencies, succeeded = [], 0
    for started, task_id in submitted:
        task = wait_terminal(api, key, task_id)
        latencies.append((time.monotonic() - started) * 1000)
        succeeded += task["status"] == "succeeded"
    wall = time.monotonic() - batch_started
    return {
        "tasks": count,
        "accepted": len(submitted),
        "rejected_at_submit": rejected,
        "succeeded": succeeded,
        "latency_ms": {"p50": percentile(latencies, 50), "p95": percentile(latencies, 95),
                       "p99": percentile(latencies, 99), "mean": round(statistics.fmean(latencies), 1)},
        "wall_clock_seconds": round(wall, 2),
        "throughput_tasks_per_second": round(succeeded / wall, 2) if wall > 0 else 0,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--api", default="http://127.0.0.1:8230")
    parser.add_argument("--tasks", type=int, default=30)
    args = parser.parse_args()
    key = os.environ["P30_OPERATOR_KEY"]
    started = time.strftime("%Y-%m-%dT%H:%M:%S%z")
    scenarios = replay(args.api, key)
    workload = load(args.api, key, args.tasks)
    out = {
        "generated_at": started,
        "environment": "native processes on one macOS host: PostgreSQL 17 on 55454, API on 8230, two executors, one sweeper. Not Docker Compose.",
        "declared_workload": {"submit_then_poll": True, "tasks": args.tasks, "steps_per_task": 2, "step_ms": 50, "executors": 2},
        "scenarios": scenarios,
        "scenarios_passed": sum(1 for s in scenarios if s["passed"]),
        "load": workload,
    }
    (ROOT / "eval" / "results.json").write_text(json.dumps(out, indent=2) + "\n")
    print(json.dumps({k: out[k] for k in ("scenarios_passed", "load")}, indent=2))


if __name__ == "__main__":
    main()
