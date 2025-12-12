Greenfield Replacement Deliverable (summary)

0. Assumptions & Missing Data (short)
- Missing: production logs/traces, DB schema & sizes, traffic SLOs, auth boundaries. Ask: provide last 30 days of logs (structured), DB DDL and sample rows, p50/p95 latency targets.

1. Collection checklist
- Code: service repos, adapters
- Logs & traces: 30-day window, sampled spans for failing requests
- Traffic: QPS, p50/p95/p99
- DB snapshots & DDL
- Test commands & runbooks

2. Background / Core Flow (inferred)
- API -> Appointment Service -> Calendar Adapter -> Persistent DB + Outbox -> Outbox processor -> Downstream
- Core state issues: missing idempotency, no transactional outbox, no circuit breakers or saga compensation

3. Current-State Scan & Root Causes (table)
Category | Symptom | Likely Root Cause | Evidence/Needed
---|---|---|---
Functionality | Duplicate calendar entries | No idempotency key nor unique constraint | Sample logs & DB rows
Performance | High p95 during failures | Immediate retries and no circuit breaker | Traffic & latency metrics
Reliability | Confirmed state without events | No transactional outbox/atomic commit | DB queries and outbox table audit
Security | PII in plaintext logs | No masking/structured logging | Example log lines
Maintainability | Few unit/integration tests | Monolith code with tight coupling | Repo layout, test coverage
Cost | Retry storms | Unbounded retries + jitter missing | Retry metrics

4. Hypotheses & Validation
- Orphaned state -> validate by checking DB transaction boundaries; fix: transactional outbox or CDC
- Cascading failures -> reproduce with delayed calendar, use circuit breaker and backoff

5. Greenfield Design (concise)
- Components: API Gateway, Appointment Service (stateless), Calendar Adapter, DB (with outbox), Outbox Processor, Reconciler
- Idempotency: store request_id with unique constraint
- Sagas & Compensation: implement compensate steps for external side effects
- Resilience: timeout per-call, retry with exponential backoff & jitter, circuit breaker with sliding window
- Observability: structured logs with request_id, metrics: retries, failures, p95 latency

6. Migration / Parallel Run
- Start with shadowing -> backfill outbox from legacy -> dual-write (read-only mode first) -> canary -> full cutover
- Rollback: route traffic back to legacy; idempotency to prevent duplication

7. Testing & Acceptance (5 canonical integration tests)
- TC1 Idempotency: send duplicate request_id; expect same appointment_id & single outbox event
- TC2 Retry+Backoff: calendar fails then succeeds; expect retry_count>0 and eventual success
- TC3 Timeout & Circuit: repeated timeouts open circuit; subsequent calls fail fast with CircuitOpen
- TC4 Compensation/Saga: calendar failure after DB write triggers compensate(cancel); state becomes failed and logs show compensation
- TC5 Reconcile/Audit: deliberate divergence (confirmed without outbox) detected by reconcile job and re-emits events

Acceptance criteria examples
- Idempotency: 0 duplicates under 1M duplicate attempts
- Availability: 99.9% of create requests within p95 target; under calendar failure, circuit must open within 3 failed attempts and fail fast (<50ms)

8. Artifacts added (paths)
- src/appointments.py: runtime demo
- mocks/calendar.py: configurable mock
- data/test_data.json: 5 canonical cases
- tests/test_post_change.py: integration tests that generate results in results/
- run_tests.sh, run_all.sh: one-click executions
- design.md & DELIVERABLE.md: analysis and plan

9. How to run
- cd oswe-mini-m22a5s330
- ./setup.sh
- ./run_all.sh
- Check artifacts: results/results_post.json, results/metrics.json, logs/log_post.txt

10. Next actions I recommend
- Provide production logs + DB snapshots
- Define SLOs and traffic profiles
- Expand mocks to include auth and downstream event consumers
- Implement transactional outbox in preferred DB and write reconciliation/repair scripts

Appendix: structured logging schema (JSON)
{
  "timestamp": "2025-12-12T14:00:00Z",
  "level": "INFO",
  "service": "appointment",
  "request_id": "<uuid-or-client-key>",
  "action": "create|cancel|compensate",
  "status": "started|created|failed|compensated",
  "error": "<error-msg|masked>",
  "duration_ms": 123
}

Contact: Senior architecture and delivery engineer (see design.md for assumptions and data requests)
