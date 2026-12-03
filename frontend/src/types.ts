export type Role = "operator" | "viewer";

export type TaskStatus =
  | "queued" | "running" | "cancel_requested" | "succeeded" | "failed" | "cancelled"
  | "deadline_exceeded" | "budget_exhausted" | "unknown_outcome";

export interface Session {
  tenant_id: string;
  caller_id: string;
  role: Role;
}

export interface Plan {
  steps: number;
  step_ms: number;
  transient_failures: number;
  notify: boolean;
  drop_ack: boolean;
}

export interface Task {
  id: string;
  tenant_id: string;
  caller_id: string;
  job_type: string;
  purpose: string;
  status: TaskStatus;
  priority: number;
  attempt: number;
  max_attempts: number;
  budget_units: number;
  steps_total: number;
  steps_done: number;
  plan: Plan;
  deadline_at: string;
  available_at: string;
  lease_owner: string | null;
  lease_expires_at: string | null;
  external_pending: boolean;
  error_code: string | null;
  error_category: string | null;
  result: Record<string, unknown> | null;
  correlation_id: string;
  created_at: string;
  updated_at: string;
  finished_at: string | null;
}

export interface TaskStep {
  step_index: number;
  kind: "compute" | "notify";
  worker_id: string;
  attempt: number;
  created_at: string;
}

export interface TaskEvent {
  id: number;
  span: string;
  worker_id: string | null;
  attempt: number;
  outcome: string;
  duration_ms: number;
  correlation_id: string;
  attributes: Record<string, unknown>;
  at: string;
}

export type WorkerState = "idle" | "busy" | "dead" | "stopped";

export interface Worker {
  worker_id: string;
  role: "executor" | "sweeper";
  host: string;
  pid: number;
  state: WorkerState;
  current_task_id: string | null;
  current_task_visible: boolean;
  heartbeat_age_ms: number;
  completed_count: number;
  recovered_count: number;
}

export interface InFlight {
  task_id: string;
  tenant_id: string;
  job_type: string;
  status: string;
  lease_owner: string;
  attempt: number;
  steps_done: number;
  steps_total: number;
  lease_expires_at: string | null;
}

export interface QueueItem {
  task_id: string;
  tenant_id: string;
  priority: number;
  attempt: number;
  available_at: string;
}

export interface Recovery {
  id: number;
  task_id: string | null;
  worker_id: string | null;
  kind: string;
  outcome: string;
  detail: Record<string, unknown>;
  at: string;
}

export interface Snapshot {
  contract: string;
  server_time: string;
  queue_depth: number;
  in_flight_count: number;
  counts_by_status: Record<string, number>;
  workers: Worker[];
  queued: QueueItem[];
  in_flight: InFlight[];
  recoveries: Recovery[];
}

export interface AuditEvent {
  id: number;
  actor: string;
  action: string;
  resource: string;
  policy_version: string;
  outcome: string;
  request_id: string;
  at: string;
}

export interface JobType {
  job_type: string;
  description: string;
  cost_per_step_units: number;
  fields: Record<string, string>;
}

export interface TaxonomyEntry {
  category: string;
  retryable: boolean;
  http_status: number;
  meaning: string;
}

export interface SourceView {
  module: string;
  path: string;
  source: string;
}
