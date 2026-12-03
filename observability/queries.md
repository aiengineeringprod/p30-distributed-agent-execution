# Observability queries

Trace events are in `task_events`, the recovery history in `recovery_events`, and decisions in `audit_events`. Every row carries `correlation_id`, `worker_id` and `attempt`.

## Prometheus (scrape `/metrics`)
```promql
p30_queue_depth                                   # tasks waiting
p30_in_flight                                     # tasks held under a lease
p30_workers_alive                                 # executors and sweeper with a fresh heartbeat
increase(p30_recovery_events_total[15m])          # recovery decisions in the last 15 minutes
p30_tasks{status="unknown_outcome"}               # needs operator reconciliation
```

## SQL (read-only, run against the `p30` database)
```sql
-- Tasks recovered from dead workers, with the reason
SELECT created_at, task_id, worker_id, detail->>'reason' AS reason, detail->>'from_worker' AS from_worker
FROM recovery_events WHERE kind = 'task.recovered' ORDER BY id DESC LIMIT 50;

-- Mean and tail time from submission to success, per tenant (seconds)
SELECT tenant_id,
  percentile_cont(0.95) WITHIN GROUP (ORDER BY EXTRACT(EPOCH FROM (finished_at - created_at))) AS p95_s
FROM tasks WHERE status = 'succeeded' GROUP BY tenant_id;

-- Steps committed more than once would show here (expected: none)
SELECT task_id, step_index, count(*) FROM task_steps GROUP BY task_id, step_index HAVING count(*) > 1;

-- Exactly-once check: every succeeded task has one completion effect
SELECT t.id FROM tasks t
LEFT JOIN effects e ON e.task_id = t.id AND e.kind = 'complete'
WHERE t.status = 'succeeded'
GROUP BY t.id HAVING count(e.effect_key) <> 1;

-- Retry storms: attempts per task
SELECT tenant_id, attempt, count(*) FROM tasks WHERE finished_at IS NOT NULL GROUP BY tenant_id, attempt ORDER BY tenant_id, attempt;

-- Unknown outcomes awaiting reconciliation
SELECT id, tenant_id, purpose, finished_at FROM tasks WHERE status = 'unknown_outcome' ORDER BY finished_at DESC;
```

## Traces
Spans: `ingress.enqueue`, `queue.claim`, `lease.renew`, `step.record`, `external.call`, `external.deliver`, `job.finish`, `job.retry`, `job.cancel_request`, `recovery.mark_dead_workers`, `recovery.reclaim`, `worker.run_task`. Export with `OTEL_EXPORTER_OTLP_ENDPOINT`. Not verified against a collector in this slice.
