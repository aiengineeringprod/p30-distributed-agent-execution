// @vitest-environment jsdom
import { cleanup, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";
import RuntimeMap from "./RuntimeMap";

const snapshot = {
  contract: "p30.v1",
  server_time: "2026-12-03T10:00:00Z",
  queue_depth: 2,
  in_flight_count: 1,
  counts_by_status: { queued: 2, running: 1 },
  workers: [
    { worker_id: "worker-a", role: "executor", host: "h", pid: 1, state: "busy", current_task_id: null,
      current_task_visible: false, heartbeat_age_ms: 120, completed_count: 3, recovered_count: 0 },
    { worker_id: "worker-b", role: "executor", host: "h", pid: 2, state: "dead", current_task_id: null,
      current_task_visible: false, heartbeat_age_ms: 9000, completed_count: 1, recovered_count: 1 },
    { worker_id: "sweeper-1", role: "sweeper", host: "h", pid: 3, state: "idle", current_task_id: null,
      current_task_visible: false, heartbeat_age_ms: 200, completed_count: 0, recovered_count: 0 },
  ],
  queued: [{ task_id: "11111111-1111-1111-1111-111111111111", tenant_id: "learning-lab", priority: 2, attempt: 0,
    available_at: "2026-12-03T10:00:00Z" }],
  in_flight: [{ task_id: "22222222-2222-2222-2222-222222222222", tenant_id: "learning-lab", job_type: "pipeline",
    status: "running", lease_owner: "worker-a", attempt: 1, steps_done: 2, steps_total: 4, lease_expires_at: null }],
  recoveries: [{ id: 7, task_id: "22222222-2222-2222-2222-222222222222", worker_id: "worker-b", kind: "task.recovered",
    outcome: "queued", detail: { reason: "owner_dead" }, at: "2026-12-03T09:59:00Z" }],
};

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

test("renders each worker node with its state, the queue depth and the recovery reason", async () => {
  vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify(snapshot), { status: 200 })));
  render(<RuntimeMap apiKey="test-key" />);
  expect(await screen.findByRole("img", { name: /Animated map of workers/ })).toBeTruthy();
  await waitFor(() => expect(screen.getByTestId("worker-worker-a").getAttribute("class")).toContain("busy"));
  expect(screen.getByTestId("worker-worker-b").getAttribute("class")).toContain("dead");
  expect(screen.getByTestId("worker-sweeper-1").getAttribute("class")).toContain("sweeper");
  expect(screen.getByRole("list", { name: "In-flight tasks" }).textContent).toContain("2/4 steps");
  expect(screen.getByRole("list", { name: "Recovery events" }).textContent).toContain("owner_dead");
});

test("shows an error note instead of the map when the snapshot cannot be read", async () => {
  vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify({ error: { code: "X", message: "Down" } }), { status: 503 })));
  render(<RuntimeMap apiKey="test-key" />);
  expect((await screen.findByRole("alert")).textContent).toContain("Down");
});
