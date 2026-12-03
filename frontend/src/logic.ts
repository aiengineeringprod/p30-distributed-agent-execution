import type { Recovery, Task, TaskStatus, Worker, WorkerState } from "./types";

export const ACTIVE_STATUSES: ReadonlySet<string> = new Set(["queued", "running", "cancel_requested"]);
export const TERMINAL_STATUSES: ReadonlySet<string> = new Set([
  "succeeded", "failed", "cancelled", "deadline_exceeded", "budget_exhausted", "unknown_outcome",
]);

export type Tone = "ok" | "warn" | "bad" | "info" | "muted";

export function isTerminal(status: string): boolean {
  return TERMINAL_STATUSES.has(status);
}

export function statusTone(status: TaskStatus): Tone {
  if (status === "succeeded") return "ok";
  if (status === "running" || status === "queued") return "info";
  if (status === "cancel_requested") return "warn";
  if (status === "cancelled") return "muted";
  return "bad";
}

/** Queued and running tasks can be cancelled; the API applies the same rule on the server. */
export function canCancel(task: Pick<Task, "status">): boolean {
  return task.status === "queued" || task.status === "running";
}

export function workerLabel(state: WorkerState): string {
  switch (state) {
    case "busy": return "Running a task";
    case "idle": return "Waiting for work";
    case "dead": return "Dead, recovering its work";
    case "stopped": return "Stopped";
  }
}

export function workerTone(state: WorkerState): Tone {
  if (state === "busy") return "info";
  if (state === "idle") return "ok";
  if (state === "dead") return "bad";
  return "muted";
}

/** A worker is fresh when its heartbeat is younger than the dead-after window. */
export function isFresh(heartbeatAgeMs: number, deadAfterMs = 3000): boolean {
  return Number.isFinite(heartbeatAgeMs) && heartbeatAgeMs >= 0 && heartbeatAgeMs < deadAfterMs;
}

export function recoveryLabel(kind: string): string {
  switch (kind) {
    case "worker.dead": return "Worker missed heartbeats";
    case "task.recovered": return "Task recovered to a new worker";
    case "task.retry_scheduled": return "Transient failure, retry scheduled";
    case "task.unknown_outcome": return "Unknown outcome, not retried";
    case "task.deadline": return "Deadline passed during recovery";
    case "task.failed_on_recovery": return "Attempts exhausted";
    case "task.cancelled_on_recovery": return "Cancel honoured during recovery";
    default: return kind;
  }
}

export function recoveryTone(kind: string): Tone {
  if (kind === "task.unknown_outcome" || kind === "task.failed_on_recovery" || kind === "worker.dead") return "bad";
  if (kind === "task.recovered" || kind === "task.retry_scheduled") return "warn";
  return "muted";
}

/** Fraction of steps committed, clamped to 0..1. */
export function progressFraction(done: number, total: number): number {
  if (!Number.isFinite(done) || !Number.isFinite(total) || total <= 0) return 0;
  return Math.min(1, Math.max(0, done / total));
}

/**
 * Points on a circle for the worker ring. Index 0 starts at the top and the ring runs clockwise,
 * so the layout is stable between polls and each worker keeps its place.
 */
export function ringPositions(count: number, cx: number, cy: number, radius: number): Array<{ x: number; y: number }> {
  if (count <= 0) return [];
  return Array.from({ length: count }, (_, index) => {
    const angle = -Math.PI / 2 + (index * 2 * Math.PI) / count;
    return {
      x: Math.round((cx + radius * Math.cos(angle)) * 100) / 100,
      y: Math.round((cy + radius * Math.sin(angle)) * 100) / 100,
    };
  });
}

export function sortWorkers(workers: Worker[]): Worker[] {
  const rank: Record<string, number> = { executor: 0, sweeper: 1 };
  return [...workers].sort((a, b) => (rank[a.role] - rank[b.role]) || a.worker_id.localeCompare(b.worker_id));
}

export function recentFirst(items: Recovery[], limit: number): Recovery[] {
  return [...items].sort((a, b) => Date.parse(b.at) - Date.parse(a.at)).slice(0, limit);
}

export interface JobForm {
  purpose: string;
  steps: number;
  step_ms: number;
  transient_failures: number;
  notify: boolean;
  drop_ack: boolean;
  deadline_ms: number;
  budget_units: number;
  max_attempts: number;
  priority: number;
}

export const defaultForm: JobForm = {
  purpose: "Index the weekly release notes",
  steps: 3, step_ms: 400, transient_failures: 0, notify: false, drop_ack: false,
  deadline_ms: 30000, budget_units: 10, max_attempts: 3, priority: 0,
};

/** Steps the plan will run, including the notify step when requested. */
export function stepsTotal(form: Pick<JobForm, "steps" | "notify">): number {
  return form.steps + (form.notify ? 1 : 0);
}

/** Builds the submission body. Bounds mirror the API; the server still validates everything. */
export function buildSubmission(form: JobForm) {
  const range = (value: number, low: number, high: number, name: string) => {
    if (!Number.isInteger(value) || value < low || value > high) {
      throw new RangeError(`${name} must be between ${low} and ${high}`);
    }
    return value;
  };
  if (form.drop_ack && !form.notify) throw new RangeError("drop_ack needs the notify step");
  const steps = range(form.steps, 1, 6, "steps");
  const budget = range(form.budget_units, 1, 100, "budget_units");
  if (budget < stepsTotal({ steps, notify: form.notify })) {
    throw new RangeError("budget_units must cover one unit per step");
  }
  return {
    job_type: "pipeline" as const,
    purpose: form.purpose.trim(),
    steps,
    step_ms: range(form.step_ms, 50, 2000, "step_ms"),
    transient_failures: range(form.transient_failures, 0, 2, "transient_failures"),
    notify: form.notify,
    drop_ack: form.drop_ack,
    deadline_ms: range(form.deadline_ms, 500, 120000, "deadline_ms"),
    budget_units: budget,
    max_attempts: range(form.max_attempts, 1, 5, "max_attempts"),
    priority: range(form.priority, 0, 9, "priority"),
  };
}

/** Quiz scoring. An unanswered question earns nothing. */
export function scoreAnswers(correct: number[], answers: Record<number, number>): number {
  return correct.filter((value, index) => answers[index] === value).length;
}
