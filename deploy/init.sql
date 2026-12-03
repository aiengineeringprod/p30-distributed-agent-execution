-- P30 schema. Applied by the postgres container on first start and by the test fixtures.
-- The loader splits on the statement terminator, so comments here must not contain one.

CREATE TABLE IF NOT EXISTS tasks (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id text NOT NULL,
  caller_id text NOT NULL,
  job_type text NOT NULL CHECK (job_type IN ('pipeline')),
  purpose text NOT NULL,
  payload jsonb NOT NULL DEFAULT '{}'::jsonb,
  status text NOT NULL CHECK (status IN ('queued','running','cancel_requested','succeeded','failed','cancelled','deadline_exceeded','budget_exhausted','unknown_outcome')),
  priority integer NOT NULL DEFAULT 0 CHECK (priority BETWEEN 0 AND 9),
  attempt integer NOT NULL DEFAULT 0 CHECK (attempt >= 0),
  max_attempts integer NOT NULL CHECK (max_attempts BETWEEN 1 AND 5),
  budget_units integer NOT NULL CHECK (budget_units BETWEEN 1 AND 100),
  steps_total integer NOT NULL CHECK (steps_total BETWEEN 1 AND 7),
  steps_done integer NOT NULL DEFAULT 0 CHECK (steps_done >= 0),
  deadline_at timestamptz NOT NULL,
  available_at timestamptz NOT NULL DEFAULT now(),
  lease_owner text,
  lease_expires_at timestamptz,
  external_pending boolean NOT NULL DEFAULT false,
  error_code text,
  error_category text,
  result jsonb,
  request_hash text NOT NULL,
  idempotency_key text,
  correlation_id text NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  finished_at timestamptz
);

CREATE UNIQUE INDEX IF NOT EXISTS tasks_idempotency_uq ON tasks (tenant_id, idempotency_key) WHERE idempotency_key IS NOT NULL;
CREATE INDEX IF NOT EXISTS tasks_claim_idx ON tasks (priority DESC, created_at, id) WHERE status = 'queued';
CREATE INDEX IF NOT EXISTS tasks_lease_idx ON tasks (lease_expires_at) WHERE status IN ('running','cancel_requested');
CREATE INDEX IF NOT EXISTS tasks_tenant_idx ON tasks (tenant_id, created_at DESC);

CREATE TABLE IF NOT EXISTS workers (
  worker_id text PRIMARY KEY,
  role text NOT NULL CHECK (role IN ('executor','sweeper')),
  host text NOT NULL,
  pid integer NOT NULL,
  state text NOT NULL CHECK (state IN ('idle','busy','dead','stopped')),
  current_task_id uuid,
  current_tenant text,
  started_at timestamptz NOT NULL DEFAULT now(),
  heartbeat_at timestamptz NOT NULL DEFAULT now(),
  completed_count integer NOT NULL DEFAULT 0,
  recovered_count integer NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS task_steps (
  task_id uuid NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
  step_index integer NOT NULL CHECK (step_index >= 0),
  kind text NOT NULL CHECK (kind IN ('compute','notify')),
  worker_id text NOT NULL,
  attempt integer NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (task_id, step_index)
);

-- Side-effect ledger. A unique key makes each effect land exactly once, however often a step is re-run.
CREATE TABLE IF NOT EXISTS effects (
  effect_key text PRIMARY KEY,
  tenant_id text NOT NULL,
  task_id uuid NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
  kind text NOT NULL,
  worker_id text NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now()
);

-- Simulated remote system for notify steps. Its writes are committed independently of the worker's ack.
CREATE TABLE IF NOT EXISTS external_deliveries (
  idempotency_key text PRIMARY KEY,
  tenant_id text NOT NULL,
  task_id uuid NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
  delivered_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS task_events (
  id bigserial PRIMARY KEY,
  task_id uuid NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
  tenant_id text NOT NULL,
  span text NOT NULL,
  worker_id text,
  attempt integer NOT NULL DEFAULT 0,
  outcome text NOT NULL,
  duration_ms integer NOT NULL DEFAULT 0,
  correlation_id text NOT NULL,
  attributes jsonb NOT NULL DEFAULT '{}'::jsonb,
  at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS task_events_task_idx ON task_events (task_id, id);

CREATE TABLE IF NOT EXISTS recovery_events (
  id bigserial PRIMARY KEY,
  tenant_id text NOT NULL,
  task_id uuid,
  worker_id text,
  kind text NOT NULL,
  outcome text NOT NULL,
  detail jsonb NOT NULL DEFAULT '{}'::jsonb,
  at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS recovery_events_at_idx ON recovery_events (at DESC);

CREATE TABLE IF NOT EXISTS audit_events (
  id bigserial PRIMARY KEY,
  tenant_id text NOT NULL,
  actor text NOT NULL,
  action text NOT NULL,
  resource text NOT NULL,
  policy_version text NOT NULL,
  outcome text NOT NULL,
  request_id text NOT NULL,
  at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS audit_events_tenant_idx ON audit_events (tenant_id, id DESC);
