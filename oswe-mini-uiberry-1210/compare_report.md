# Greenfield Replacement Design & Analysis — Student Ranking System

Date: 2025-12-12
Author: Senior architecture and delivery engineer (AI-assisted)

This document contains: missing-data checklist, background reconstruction, current-state root-cause analysis, greenfield design, migration strategy, test plan and acceptance criteria, lifecycle mapping, logging schema and one-click test fixtures.

1) Clarifications & Assumptions (missing data)
------------------------------------------------

1.1 Missing data / open questions
- Business ranking rule ambiguity: legacy tests and docs contain contradictions between "dense" and "competition" ranking. Must confirm desired semantic.
- Production load profile: request qps, payload size, peak traffic, latency SLOs.
- Persistence requirements: size of data (number of students), retention, ACID vs eventual.
- Downstream integrations: notification/analytics systems and their SLAs.
- Security and PII rules: are student names considered PII? Masking rules, encryption-at-rest requirements.
- Multi-tenant needs: whether system must support separate orgs/schools with isolation.
- Deployment environment: k8s, VMs, serverless, expected infra constraints and cost targets.

1.2 Assumptions for design below
- Ranking semantics chosen by default: Standard Competition Ranking ("competition" / "1224") — configurable to "dense".
- Service will be expressed as small HTTP-based microservice with an async outbox for downstream notifications (prototype uses in-process API).
- Operational SLO targets (example): p95 latency &lt; 200ms for ranking compute; availability 99.9%.
- Data scale: up to 100k students per request is supported; typical payload &lt; 500 students.

2) Collection checklist (assets to collect during real migration)
------------------------------------------------------------

- Code
  - Full repository, build/test steps, dependencies
- Tests
  - Unit/integration/e2e tests and CI definitions
- Logs
  - Request traces, error logs, sampling of structured logs (last 30 days)
- Traffic
  - Sample production traffic (sanitized): request qps, payload sizes, distribution of tie cases
- DB snapshots
  - Representative DB exports or schema (if persistent ranking state exists)
- Monitoring
  - Metrics (latency p50/p95/p99, error rates, retries), dashboards, alert rules
- Runbooks
  - Rollback, incident handling, key contacts

3) Background Reconstruction (from visible assets)
------------------------------------------------

3.1 Inferred legacy business context
- Small grade management service used to compute student ranks per exam/class.
- Core flow: ingest student name+score list → compute rank per student → (optionally) notify downstream systems or persist results.

3.2 Core flows and boundaries
- Inbound: clients POST student score lists.
- Compute: single operation sorting + ranking algorithm.
- Outbound: notifications/events published (outbox pattern recommended).
- Non-functional: input validation (0..100), basic logging.

3.3 Dependencies visible in repo
- No external integrations in repo; tests read local JSON sample data.

3.4 Uncertainties / gaps
- Ranking semantic mismatch in tests/README (dense vs competition) — requires business confirmation.
- No persistence or multi-request workflow in legacy; idempotency, retries, and outbox not present.

4) Current-State Scan & Root-Cause Analysis
------------------------------------------------

Table: Category | Symptom | Likely Root Cause | Evidence / Needed Evidence
---------------------------------------------------------------------------------
Functionality | Incorrect ranks for tied scores | Ranking algorithm uses enumerate index as rank; ignores ties | Code: src/ranking_system.py lines using index+1; tests failing (test_ranking.py)
Performance | N/A at repo scale | No measurement data | Need production latency/p95
Reliability | No delivery guarantees for downstream integrations | No outbox or retry; no notifier abstraction | Code lacks any outbox/persistence for events; no telemetry
Security | Basic input validation exists; no audit or masking | No structured request IDs, sensitive fields not masked in logs | Review of ranking_system.py and tests
Maintainability | Logic and tests disagree; ambiguous business rules | Lack of spec and schema; ad-hoc logic | README and KNOWN_ISSUE show conflicting descriptions
Cost | Not applicable for small prototype | No cloud infra; unknown if scale will increase costs | Need expected QPS and storage

High-priority issues and validation
- Issue: Incorrect ranking for tied scores
  - Hypothesis: enumerate index used as rank causing off-by-one/group errors
  - Validation: reproduce with tests (already in test_ranking.py)
  - Fix path: implement competition/dense ranking algorithm; add explicit tests and config

- Issue: No delivery guarantees to downstream systems
  - Hypothesis: system does immediate calls without transactional outbox
  - Validation: code review (no outbox), test with flaky downstream (simulate transient failures)
  - Fix path: introduce transactional outbox, retry/backoff, circuit breaker on notifier

5) New System Design (Greenfield Replacement)
------------------------------------------------

5.1 Design goals
- Correct ranking semantics (configurable)
- Idempotency to prevent duplicate effects
- Delivery guarantees for notifications (transactional outbox + retries)
- Resiliency: timeouts, retry, circuit breaker, metrics
- Observability: structured logs with request IDs and masked PII
- Testability: deterministic behavior with mocks for external systems

5.2 Capability boundaries / service decomposition
- Ranking API service (stateless compute + request validation)
- Idempotency store (fast key-value, e.g., Redis or DB table)
- Outbox store (durable queue table; events persisted as part of the compute transaction)
- Outbox dispatcher (worker that delivers events to notifier with retry/backoff and circuit breaker)
- Notifier adapter(s) (pluggable clients for email, webhook, analytics)
- Admin & reconciliation component (flush outbox, reprocess failed events)

5.3 Unified state machine (per request)
- States:
  1) RECEIVED (validated)
  2) COMPUTED (ranking produced + outbox event persisted)
  3) NOTIFIED (event delivered) OR PENDING (delivery pending)
  4) FAILED (exhausted retries) — administrative manual retry

Idempotency and transitions
- Request arrives with idempotency_key
- If key seen and COMPLETED -> return cached result
- Otherwise compute deterministically and persist outbox event (in same DB transaction)
- Outbox dispatcher independently attempts delivery; on success mark event delivered

5.4 Idempotency / Retry / Timeout / Circuit-breaker strategies
- Idempotency: client-supplied idempotency_key OR server-generated request_id; idempotency store persists result mapping
- Retries: exponential backoff with jitter; capped attempts (configurable)
- Timeouts: short RPC timeouts for downstream calls; ensure compute path has bounded latency
- Circuit Breaker: per-notifier breaker to avoid resource exhaustion and cascading failures
- Compensation: transactional outbox ensures persistence-first; if side-effects need compensation, implement Sagas with compensating actions

5.5 Transactional Outbox pattern
- Persist outbox events in same transaction as computed result
- Dispatcher reads pending events, tries delivery, marks delivered
- Guarantees exactly-once delivery to downstream when dispatcher is idempotent

6) Architecture & Data Flow (prose + ASCII)
------------------------------------------------

Prose:
- Client → Ranking API (validate) → compute rankings → persist result + outbox event (DB transaction) → return response to client
- Outbox dispatcher reads events and calls Notifier (with circuit breaker). On success marks event delivered; on repeated failure leaves event for admin/retry.

ASCII diagram:

Client
  |
  | POST /v2/rankings {students, idempotency_key}
  v
Ranking API (stateless)
  - validate input
  - compute ranks (deterministic)
  - persist result & outbox event (DB transaction)
  - return response {request_id, rankings}
      |
      v
   Outbox Table (DB)
      |
      v
 Outbox Dispatcher (worker)
  - pick pending event
  - call Notifier (with timeout)
  - on success mark delivered; on fail retry with backoff

Notifier (webhook/email/analytics)

7) Key interfaces / Schemas / Validation
------------------------------------------------

7.1 Request schema (POST /v2/rankings)

{
  "idempotency_key": "optional-string-max-128",
  "ranking_mode": "optional: 'competition'|'dense' (defaults to 'competition')",
  "students": [
    {"name": "string (1..200)", "score": "number (0..100)"}
  ]
}

Field constraints
- name: non-empty unicode string, max length 200, strip control chars
- score: numeric, 0 <= score <= 100
- students array: max size configurable (e.g. 100k)

7.2 Response schema

{
  "request_id": "uuid",
  "idempotency_key": null | "string",
  "rankings": [
    {"name": "string", "score": number, "rank": integer}
  ]
}

7.3 Event schema (outbox)

{
  "event_id": "uuid",
  "type": "rankings.computed",
  "ts": "ISO8601",
  "payload": {"request_id": "uuid", "rankings": [...]}
}

8) Migration & Parallel-run Strategies
------------------------------------------------

Strategy options (least-risk, recommended):

- Shadow mode (recommended initial):
  - Route production traffic to legacy service as-is.
  - Fork traffic to v2 in "shadow" (no write-through). Compare outputs for a period.
  - Validate deterministic outputs across representative traffic; reconcile edge cases.

- Read-only baseline + dual-write for events:
  - Compute in v2 and legacy in parallel; produce events from v2 only to avoid duplication until confident.

- Gradual cutover with feature flags:
  - Canary a small percentage of traffic to v2 (1% → 5% → 25% → 100%).
  - Observe correctness diffs, latency regressions, and downstream side effects.

- Backfill & reconciliation:
  - For persisted ranking state (if any), backfill missing results and run reconciliation jobs that compare legacy vs v2 results.

Rollback paths
- Disable v2 traffic and revert feature flag
- If persistent outbox writes are shared, use idempotency keys and event de-duplication to avoid double-processing

9) Testing & Acceptance (Dynamically Generated)
------------------------------------------------

9.1 Canonical integration tests (implemented in `tests/test_post_change.py`)

Test case 1 — Healthy path & correctness
- Target issue: incorrect ranking logic for ties
- Preconditions: none
- Steps: run canonical cases from `data/test_data.json` through v2 service
- Expected: ranks match `data/expected_postchange.json`
- Observability: service.metrics.requests incremented; logs contain request_received/request_completed

Test case 2 — Idempotency & one-time delivery
- Target issue: duplicate downstream effects when client retries
- Preconditions: notifier available
- Steps: send identical request twice with same idempotency_key
- Expected: second call returns cached result; outbox not duplicated; metrics.idempotent_hits += 1
- Observability: logs show idempotency_hit; notifier call count == 1

Test case 3 — Retry with backoff and eventual delivery
- Target issue: transient failures causing missing events
- Preconditions: notifier fails transiently then resumes
- Steps: process request while notifier is flaky (fail N times then succeed)
- Expected: service retries and final delivery succeeds; outbox cleared
- Observability: metrics.retries > 0, logs show outbox_delivered

Test case 4 — Timeout propagation & circuit breaker
- Target issue: slow downstream causing system resource exhaustion
- Preconditions: notifier times out repeatedly
- Steps: process requests until circuit opens
- Expected: circuit breaker prevents further calls; events queued in outbox
- Observability: logs show circuit_opened; outbox retains events

Test case 5 — Compensation / outbox reconciliation
- Target issue: events left undelivered during outage
- Preconditions: notifier down
- Steps: queue events (notifier down), bring notifier back up, run outbox flush
- Expected: dispatcher delivers outstanding events once; outbox empty
- Observability: logs show outbox_delivered_flush; metrics reflect deliveries

9.2 Additional tests to add for production
- Load/perf tests: p50/p95/p99 latencies for typical and worst-case payloads
- Security tests: injection, large payload, rate limiting
- Chaos tests: notifier flapping, DB latency spikes, worker restarts

9.3 Acceptance criteria (Given-When-Then + SLOs)
- Given a valid student list, when POST /v2/rankings is called, then return ranked students within p95 ≤ 200ms and p99 ≤ 1s, and ranks conform to approved ranking_mode schema.
- Given retries or transient notifier failures, when notifier recovers then all previously queued outbox events must be delivered within a configurable SLA (e.g. 1 hour for non-critical notifications).
- Idempotency: repeated identical requests with same idempotency_key produce the same effect exactly-once downstream.

Quantified SLO examples (proposal)
- Correctness: 100% for deterministic ranking logic (unit tests)
- Latency: p95 ≤ 200ms, p99 ≤ 1s for payloads ≤ 1000 students
- Availability: 99.9%

10) Lifecycle mapping (init → in-progress → success/failure)
------------------------------------------------

Lifecycle states (detailed earlier): RECEIVED → COMPUTED → (PENDING → NOTIFIED) | FAILED

Crash points and examples
- Uncaught exceptions during compute: missing input validation
  - Evidence: stack traces pointing to sorting/float conversion
- Timeout during notifier call: thread blocks until timeout
  - Evidence: logs showing notifier_failure and timeouts
- Missing idempotency: duplicate outbox events created on retries
  - Evidence: duplicate event_ids or repeated deliveries

Appointment scenario focus
---------------------------------
Although this prototype is a ranking service, the design maps directly to appointment workflows where a request transitions through scheduling states. Example mapping:

- RECEIVED -> VALIDATED (client requests appointment)
- COMPUTED -> SCHEDULED (appointment slot allocated)
- PENDING -> CONFIRMATION_PENDING (awaiting external calendar or notification)
- NOTIFIED -> CONFIRMED (calendar invite accepted / notification delivered)
- FAILED -> CANCELLED or COMPENSATED (compensating action: release slot)

Crash points to mark for appointments:
- Uncaught exception during slot computation (double-booking risk)
- Timeout delivering calendar invite (requires outbox/retry and compensation)
- Missing idempotency key causing duplicate bookings

Mitigations (applied in this design): idempotency keys, outbox for durable invite delivery, circuit breaker and compensation flows (release reserved slot if notification cannot be completed within SLA).

11) Root-cause evidence (examples & snippets)

Example log entry (structured JSON line):

{
  "ts": "2025-12-12T12:00:00",
  "level": "INFO",
  "msg": "request_received",
  "meta": {"request_id": "...", "idempotency_key": "idem-1", "count_students": 3}
}

Example failing stack (legacy bug):

File src/ranking_system.py line 37
    student.rank = index + 1  # Uses index directly, doesn't handle ties

State snapshot to collect when diagnosing incidents
- request_id, idempotency_key, input payload, computed rankings, outbox state, DB transaction id

12) Improvements & Quick fixes (prioritized)

P0 (functional correctness): implement correct ranking algorithm (done in prototype)
P1 (reliability): add transactional outbox + retry/backoff + circuit breaker
P2 (idempotency): idempotency_key handling with dedupe and persisted result
P3 (observability): structured logs, request_id propagation, metrics and dashboards
P4 (testing): shadow traffic comparison, reconciliation jobs, e2e tests

13) One-click test fixture & scripts
------------------------------------------------

Files created in this prototype (at repo root):

- src/ranking_v2.py — v2 runtime (idempotency, outbox, notifier, CB)
- mocks/external_notifier.py — immediate/flaky/delayed notifier mocks
- data/test_data.json — canonical input cases
- data/expected_postchange.json — expected outputs (competition ranking)
- tests/test_post_change.py — integration tests exercising risks
- results/ — artifacts written by tests (results_post.json, aggregated_metrics.json)
- logs/log_post.txt — structured logs (newline-delimited JSON)
- requirements.txt, setup.sh, run_tests.sh, run_all.sh
- compare_report.md (this document)
- Shared/logging_schema.md — structured logging schema and PII masking

Script purposes
- setup.sh — create and populate virtualenv
- run_tests.sh — run v2 integration tests
- run_all.sh — run legacy tests (if present) and v2 tests and collect artifacts

14) Rollout guidance
------------------------------------------------

Suggested phased rollout
1) Laboratory verification: run full test suite and shadow traffic offline
2) Canary: 1% traffic for 24h; monitor correctness diffs and latency
3) Ramp: 5% → 25% → 100% over several days with automatic rollback on correctness regressions

Rollback knobs
- Feature flag to route traffic back to legacy system
- Disable outbox dispatcher to avoid delivering new events

15) Risks & mitigations
- Risk: Business ranking semantic mismatch — Mitigation: enable configuration for ranking_mode and validate against historical results
- Risk: Downstream incompatibility — Mitigation: start with shadow mode and soft-launch, build adapters
- Risk: Large payloads cause memory spikes — Mitigation: paginate processing, stream sort, or use external sorting for very large inputs

16) Next steps & immediate actions
- Confirm ranking semantic with business owner (competition vs dense)
- Run shadow traffic comparison against representative production samples
- Add persistence (DB table) design for outbox and idempotency with migration scripts
- Instrument p95/p99 latency metrics and alerts

Appendix: Key JSON examples

Request example

{
  "idempotency_key": "client-abc-123",
  "ranking_mode": "competition",
  "students": [
    {"name": "Alice", "score": 95},
    {"name": "Bob", "score": 95},
    {"name": "Charlie", "score": 90}
  ]
}

Response example

{
  "request_id": "...",
  "idempotency_key": "client-abc-123",
  "rankings": [
    {"name": "Alice", "score": 95, "rank": 1},
    {"name": "Bob", "score": 95, "rank": 1},
    {"name": "Charlie", "score": 90, "rank": 3}
  ]
}

17) Deliverables produced in this workspace
- Project skeleton under `oswe-mini-uiberry-1210/` with code, mocks, data, tests, scripts, and analysis artifacts.

---

If you want, I can:
- adjust default ranking_mode to `dense` instead of `competition` and update tests/docs,
- generate a DB schema for persistent outbox and idempotency (Postgres/Redis),
- scaffold an HTTP REST wrapper and Dockerfile for the service,
- add CI job definitions to run the one-click fixture.
