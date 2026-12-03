import { describe, expect, it } from "vitest";
import {
  buildSubmission, canCancel, defaultForm, isFresh, isTerminal, progressFraction, recoveryLabel,
  recoveryTone, recentFirst, ringPositions, sortWorkers, statusTone, stepsTotal, workerLabel,
} from "./logic";
import type { Recovery, Worker } from "./types";

describe("task status", () => {
  it("maps terminal states and tones", () => {
    expect(isTerminal("succeeded")).toBe(true);
    expect(isTerminal("running")).toBe(false);
    expect(statusTone("succeeded")).toBe("ok");
    expect(statusTone("unknown_outcome")).toBe("bad");
    expect(statusTone("cancel_requested")).toBe("warn");
  });

  it("allows cancel only while queued or running", () => {
    expect(canCancel({ status: "queued" })).toBe(true);
    expect(canCancel({ status: "running" })).toBe(true);
    expect(canCancel({ status: "succeeded" })).toBe(false);
    expect(canCancel({ status: "cancel_requested" })).toBe(false);
  });
});

describe("workers and heartbeats", () => {
  it("labels each worker state", () => {
    expect(workerLabel("busy")).toBe("Running a task");
    expect(workerLabel("dead")).toContain("recovering");
  });

  it("treats a heartbeat inside the window as fresh, and the window edge as stale", () => {
    expect(isFresh(0)).toBe(true);
    expect(isFresh(2999)).toBe(true);
    expect(isFresh(3000)).toBe(false);
    expect(isFresh(Number.NaN)).toBe(false);
    expect(isFresh(-1)).toBe(false);
  });

  it("sorts executors before the sweeper, then by id", () => {
    const make = (id: string, role: Worker["role"]) => ({ worker_id: id, role }) as Worker;
    const ordered = sortWorkers([make("sweeper-1", "sweeper"), make("exec-b", "executor"), make("exec-a", "executor")]);
    expect(ordered.map((w) => w.worker_id)).toEqual(["exec-a", "exec-b", "sweeper-1"]);
  });
});

describe("ring layout for the animated map", () => {
  it("places nodes on the circle, starting at the top and running clockwise", () => {
    const points = ringPositions(4, 200, 200, 100);
    expect(points).toHaveLength(4);
    expect(points[0].x).toBeCloseTo(200, 1);
    expect(points[0].y).toBeCloseTo(100, 1);
    expect(points[1].x).toBeCloseTo(300, 1);
    for (const point of points) {
      expect(Math.hypot(point.x - 200, point.y - 200)).toBeCloseTo(100, 0);
    }
  });

  it("returns nothing for an empty ring", () => {
    expect(ringPositions(0, 0, 0, 10)).toEqual([]);
  });
});

describe("progress and recovery copy", () => {
  it("clamps progress and guards against zero totals", () => {
    expect(progressFraction(2, 4)).toBe(0.5);
    expect(progressFraction(9, 4)).toBe(1);
    expect(progressFraction(1, 0)).toBe(0);
  });

  it("explains every recovery kind the API can emit", () => {
    for (const kind of ["worker.dead", "task.recovered", "task.retry_scheduled", "task.unknown_outcome",
      "task.deadline", "task.failed_on_recovery", "task.cancelled_on_recovery"]) {
      expect(recoveryLabel(kind)).not.toBe(kind);
    }
    expect(recoveryTone("task.unknown_outcome")).toBe("bad");
    expect(recoveryTone("task.recovered")).toBe("warn");
  });

  it("orders recovery events newest first and limits the list", () => {
    const items = [
      { id: 1, at: "2026-12-03T10:00:00Z" },
      { id: 2, at: "2026-12-03T10:05:00Z" },
      { id: 3, at: "2026-12-03T10:02:00Z" },
    ] as Recovery[];
    expect(recentFirst(items, 2).map((r) => r.id)).toEqual([2, 3]);
  });
});

describe("submission builder", () => {
  it("builds a valid body from the defaults", () => {
    const body = buildSubmission(defaultForm);
    expect(body.job_type).toBe("pipeline");
    expect(body.steps).toBe(3);
    expect(body.budget_units).toBe(10);
  });

  it("counts the notify step in the budget check", () => {
    expect(stepsTotal({ steps: 3, notify: true })).toBe(4);
    expect(() => buildSubmission({ ...defaultForm, steps: 4, notify: true, budget_units: 4 })).toThrow(RangeError);
    expect(buildSubmission({ ...defaultForm, steps: 4, notify: true, budget_units: 5 }).notify).toBe(true);
  });

  it("refuses drop_ack without a notify step", () => {
    expect(() => buildSubmission({ ...defaultForm, drop_ack: true, notify: false })).toThrow(/notify/);
  });

  it("enforces the same edges as the API", () => {
    expect(() => buildSubmission({ ...defaultForm, steps: 0 })).toThrow(RangeError);
    expect(() => buildSubmission({ ...defaultForm, steps: 7 })).toThrow(RangeError);
    expect(() => buildSubmission({ ...defaultForm, step_ms: 49 })).toThrow(RangeError);
    expect(() => buildSubmission({ ...defaultForm, transient_failures: 3 })).toThrow(RangeError);
    expect(buildSubmission({ ...defaultForm, steps: 6, step_ms: 2000, budget_units: 6 }).steps).toBe(6);
  });
});
