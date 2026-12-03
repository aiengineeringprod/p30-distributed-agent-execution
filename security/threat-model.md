# Threat model: P30 distributed agent execution

Scope: API, workers, sweeper, PostgreSQL, UI. Trust boundaries: browser to nginx/API (API key), API to database, worker to database, worker to a remote system (notify step). No model or untrusted document content is processed in this slice.

| STRIDE | Threat | Control | Test or evidence | Residual risk |
|---|---|---|---|---|
| Spoofing | A caller presents a guessed key | Constant-time comparison; keys must be 32+ characters; unknown keys 401 | `test_missing_or_unknown_key_returns_401_envelope`, `test_short_keys_are_refused...` | Key theft. Rotation is manual |
| Spoofing | A client claims another tenant in the body | Body models forbid extra fields; tenant only from the key | `test_tenant_in_the_body_is_rejected_not_trusted` | None known |
| Tampering | A stale worker overwrites a reclaimed task | Fenced writes on lease owner and status | `test_stale_owner_cannot_renew_finish_or_record` | Fence bypass by a future write path. Mitigated by ADR 0001 |
| Tampering | Duplicate step records or effects | Unique keys on steps and effects; `ON CONFLICT DO NOTHING` | `test_replayed_step_writes_its_ledger_effect_exactly_once`, kill test | None known |
| Repudiation | Who submitted, cancelled or recovered a task | Audit rows for submit, cancel, finish and reclaim with actor and request id | `test_audit_records_the_submission...` | Audit is not tamper-evident (no hash chain) |
| Information disclosure | Cross-tenant reads | Tenant filter in every read; 404 for foreign ids; masked snapshot | `test_cross_tenant_read_and_cancel_are_not_found`, `test_snapshot_masks...`, `test_other_tenants_cannot_see_or_cancel_a_task` | Queue depth is aggregate across tenants |
| Information disclosure | Keys or config through Code Explained | Allowlisted modules only; path traversal refused | `test_only_allowlisted_modules_are_served`, `test_source_path_traversal_is_refused` | Source code itself is visible to any key holder |
| Information disclosure | Payload content in errors or logs | Validation errors name fields only; logs carry ids and states | Code review of `main.py` and workers | Purpose text is stored and returned to its tenant |
| Denial of service | Oversized plans or flooding | Steps 1..6, step time 50..2000 ms, budget and deadline bounds; claim batch of one | Contract bound tests | No request-rate limit in this slice |
| Denial of service | A worker holds a task forever | Lease expiry, dead-after window, deadlines | `test_deadline_passed_during_recovery...`, kill test | Recovery latency of about 5 s by default |
| Elevation of privilege | Viewer submits or cancels | Role check at the enforcement point; deny by default | `test_viewer_cannot_submit_or_cancel`, `test_viewer_privilege_probe...` | None known |
| Elevation of privilege | Unknown job type runs arbitrary code | Job allowlist (`jobs/__init__.py`); `job_type` is a Literal | `test_unknown_job_type_is_not_submittable` | Adding a job type is a code change |
| Injection | SQL through filters or purpose text | Parameterised SQL everywhere; purpose stored as data | `test_status_filter_with_sql_metacharacters_is_inert`, `test_injected_instructions...` | Future raw SQL additions must stay parameterised |
| Side effects | Remote action sent twice, or a guessed success | `external_pending` plus unknown outcome; no automatic retry | `test_unknown_outcome_is_recorded_and_never_retried`, scenario `dropped-ack-unknown-outcome` | Needs operator reconciliation |

## Residual risks and human intervention
- Unknown outcomes need a person to check the remote system with its idempotency key (`external_deliveries`) before any retry.
- Secrets live in `.env` locally and in environment variables in Compose. A secret manager is needed for production.
- No TLS inside Compose. Terminate TLS at the gateway before any non-local exposure.
- Rate limiting, quotas and key rotation are deferred.
