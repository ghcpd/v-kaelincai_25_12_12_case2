Design & Analysis for Greenfield Replacement (Appointment System)

1. Clarifications & Missing Data

1.1 Missing Data / Assumptions
- Exact production traffic volume, latency SLOs, and SLA targets (assume low-to-medium QPS; we will specify SLOs later).
- DB schema and transactional guarantees; assume relational DB with ACID for core state, with possibility to use append-only outbox table.
- Authentication/authorization details and sensitive fields in payloads (assume PII present — mask in logs).
- Existing operational metrics, traces, and failure logs (request IDs, stack traces). We need recent logs and failure samples.

1.2 Collection checklist (minimum)
- Code: all services, deployment manifests, Dockerfiles
- Logs: last 30 days of logs, structured logging examples with request IDs
- Traces: sampled distributed traces for failing requests
- Traffic: p95/p99 latency per endpoint, QPS
- DB snapshots: schema, sample rows for appointments, outbox
- Test commands & run recordings
- Incident postmortems for outages

2. Background Reconstruction (Inferred)
- The legacy system appears to handle appointment creation and ranking; core flow: API -> appointment scheduling with external calendar -> store state -> outbox for downstream systems.
- Weaknesses: no idempotency, poor retry/backoff, missing timeout propagation, potential for orphaned state (confirmed in DB but no outbox event), no Saga compensation.
- Dependencies: external calendar service, persistent storage, downstream consumers of outbox.
- Uncertainties: how many downstream consumers rely on outbox ordering; whether the calendar supports idempotent create calls.

3. Current-State Scan & Root-Cause Table

Category | Symptom | Likely Root Cause | Evidence / Needed Evidence
---|---|---|---
Functionality | Duplicate appointments on retry | No idempotency keys enforced | Test traces showing duplicate calendar ids
Performance | High p95 during spikes | No circuit breaker, retries amplify load | Traffic patterns; calendar latencies
Reliability | Orphaned confirmed state without outbox | No transactional outbox/outbox not durable | DB snapshot showing confirmed state with no outbox
Security | Sensitive data in plain logs | No structured logging with masking | Sample logs
Maintainability | Monolith with mixed responsibilities | Lack of service boundaries; missing tests | Repo layout; lack of tests
Cost | Excess external retries | Retry storm without backoff | Metrics for retry counts

4. High-Priority Issues: Hypotheses and Validation
- Issue: Orphaned state (confirmed but missing outbox)
  - Hypothesis: write to DB succeeded but outbox write failed/was lost
  - Validation: check DB transaction boundaries, outbox persistence logs, reconcile runs
  - Fix path: implement transactional outbox (single DB tx) or use change-data-capture (CDC) pattern; ensure outbox is append-only and processed by a reliable consumer

- Issue: Cascade failures due to calendar timeouts
  - Hypothesis: retries are immediate and amplify latency; no circuit breaker
  - Validation: reproduce with mock calendar returning timeouts; observe p95 increases and circuit stays closed
  - Fix path: exponential backoff with jitter, circuit breaker that opens after threshold, fail fast for new requests

5. Greenfield Design (Target State)

5.1 Capability boundaries
- API Gateway: auth, rate limiting
- Appointment Service (stateless runtime + DB): owns core state and outbox
- Calendar Adapter (sidecar or library): translates to external calendar, supports idempotency keys
- Outbox Processor: reliable delivery to downstream events
- Reconciler/Audit Service: periodically validates DB vs outbox and drives compensation

5.2 Service decomposition and state machine
- Appointment lifecycle: INIT -> PENDING -> CONFIRMED -> COMPLETED/CANCELLED/FAILED
- Each transition emits an event to outbox; outbox guaranteed by DB transaction
- Idempotency: request_id stored with first write; repeated requests return same result without mutating downstream
- Sagas: compensation steps for FAILED->CANCELLED (call calendar cancel, emit compensated event)

5.3 Idempotency / Retry / Circuit strategies
- Idempotency: accept idempotency key from clients; persist with unique constraint and return existing row on conflict
- Retry: exponential backoff with jitter, capped attempts, and observability (retry_count metric)
- Circuit Breaker: per-backend CB with sliding window; open after N failures, half-open probe
- Timeouts: set per-call timeout with context propagation; fail fast

5.4 Architecture Diagram (ASCII)

Client -> API Gateway -> Appointment Service -> (DB + Outbox) --> Outbox Processor -> Downstream
                                         |
                                         v
                                    Calendar Adapter (external)

5.5 Key Interfaces / Schemas
- Appointment entity (DB): id (uuid), request_id (string, unique), status(enum), calendar_id, payload(jsonb), created_at, updated_at
- Outbox record: id, aggregate_id, event_type, payload, processed_at
- Validation: request_id max 64 chars, title max 256 chars, timestamps RFC3339

6. Migration & Parallel Run
- Start with read-only shadowing: send copies of traffic to new service (analysis mode)
- Create outbox table and backfill: read legacy confirmed appointments and write outbox events
- Dual-write (if safe): API writes to both legacy and new until consumers validated
- Cutover: change API Gateway traffic % gradually; monitor reconcile and duplicate detection
- Rollback: route traffic back to legacy; ensure idempotency keys prevent duplication

7. Testing & Acceptance (Dynamically Generated)

7.1 Test cases (derived from crash points)
- TC1: Idempotency
  - Preconditions: empty DB; same request_id sent twice
  - Steps: send two identical create requests
  - Expected: second returns same appointment id; outbox has one event
  - Observability: logs include "idempotent-hit"

- TC2: Retry with backoff
  - Preconditions: calendar endpoint fails first 2 attempts then succeeds
  - Steps: send create request
  - Expected: succeed, retry_count>=2
  - Observability: metrics: retry_count, logs show attempts

- TC3: Timeout propagation and circuit breaker
  - Preconditions: calendar times out repeatedly
  - Steps: send multiple create requests until circuit opens
  - Expected: later requests get CircuitOpen error; circuit opens after threshold
  - Observability: logs show "circuit-opened", "circuit-open"

- TC4: Compensation / Saga / Outbox
  - Preconditions: calendar succeeded but outbox fails to persist (simulate)
  - Steps: create appointment where outbox write fails
  - Expected: compensation executes (calendar cancel), appointment status = failed or cancelled
  - Observability: events for compensation, logs show "compensated" or "compensation-failed"

- TC5: Audit / Reconciliation
  - Preconditions: state divergence exists (confirmed in DB, missing outbox)
  - Steps: run reconcile job
  - Expected: reconcile reports divergence and can re-emit outbox
  - Observability: reconciliation log and metrics

7.2 Acceptance Criteria (example)
- Given 99% of create requests are processed within 500ms, When calendar latency spikes to 2s, Then circuit opens within 3 failed attempts and subsequent requests fail fast under 50ms
- Idempotency: Given duplicate request within 24h, Then service must not create duplicate calendar events (0 duplicates)

8. Structured Logging Schema
- Fields: timestamp, level, request_id, service, action, status, error, duration_ms
- Masking: mask PII fields (names/emails) in payloads in logs
- Example: {"ts":"...","level":"INFO","request_id":"r1","service":"appointment","action":"create","status":"created"}

9. One-Click Test Fixture
- run_tests.sh: executes the integration scenarios above and writes results/metrics
- tests produce results_post.json, metrics.json, aggregated_metrics.json and logs in logs/

10. Next Steps / Data Requests
- Provide production logs and sample failed request traces
- Provide DB schema and counts for appointments table
- Provide expected SLOs (p50/p95/p99) for create and cancel endpoints

Appendix: Scripts & Files in this prototype
- src/appointments.py: core runtime
- mocks/calendar.py: mock external service
- tests/test_post_change.py: executes five canonical cases
- data/test_data.json: five cases
- run_tests.sh: runs pytest + collects results
- design.md: this document
