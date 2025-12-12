**3.1 Clarification & Data Collection**

- Missing data / assumptions:
  - No service-level SLAs, throughput targets, nor explicit user/client patterns were supplied.
  - No real DB schema or persistence model; tests show per-request snapshots are required.
  - The legacy repo contains a bug which reveals ties handling: inconsistent expectation suggests missing domain requirement (dense vs competition ranking).
  - No monitoring/observability config is provided; assume logging/metrics should be added.
  - No authentication/authorization required in legacy code; assume API will run within internal network behind WAF/ACL.

- Collection checklist:
  - Code: All source of record for ranking and request handling.
  - Logs: Application & infrastructure logs for historical errors (stack traces shown in tests). Collect sampling of log lines and request IDs.
  - Traffic: Typical request/response sizes; traffic volume & concurrency.
  - DB snapshots: Student tables / existing stored rankings for backfills.
  - Tests: Legacy test cases and known edge cases (ties) and their expected ranking semantics.
  - Performance: p50/p95 latency metrics.

**3.2 Background Reconstruction (Model Output)**

From `issue_project` assets:
- Legacy domain: student-grade ranking. The primary operation computes a ranking list from a list of students with scores.
- Intended behavior per tests: competition ranking (ranks are shared, and next rank is index-based) - the complex test demonstrates competition ranking example: 1,1,3,3,3,6.
- Observed: legacy RankingSystem uses index+1 for rank assignment, which incorrectly handles ties.

Uncertainties:
- Which ranking semantics are canonical to the business (dense vs competition): we accept `competition ranking` given complex test expectation.
- Whether persistent storage should accept payloads or only read from DB; chosen approach supports both snapshot and write.

**3.3 Current-State Scan & Root-Cause Analysis**

Categories with findings:

| Category | Symptom | Likely Root Cause | Evidence / Needed Evidence |
|---|---|---|---|
| Functionality | Incorrect ranks for tied scores | Rank is derived from enumeration index (index+1) rather than accounting for equal scores | `calculate_rankings` uses enumerate index; tests failing in `tests/test_ranking.py` verify expected rankings|
| Maintainability | Single monolith script with imperative logic and no API or integration test harness | No separation of concerns for ranking vs persistence vs API | Single file code with many responsibilities in `ranking_system.py` |
| Reliability | Missing idempotency and no outbox; DB write errors can cause data loss | No transactional outbox; single write path | Tests show failure modes; we added store failing tests to explore reliability |
| Performance | No metrics/latency measurement | No instrumentation or simulation of load causes unknown latency behavior | No monitoring/metrics configuration found in repo |
| Security | No authentication or protection on endpoints | Design is for example; must add auth for production | Not present in repo, no tests for auth |
| Cost | In-memory storage and file-based testing; no scale plan | Not relevant for sample repo; needs capacity plan | N/A (example)

High-priority issues & validation paths:
- Ranking correctness (functional): Hypothesis: incorrect rank calculation. Validate with automated tests; fixed by implementing competition ranking algorithm. Tests validate multiple tie scenarios.
- Missing idempotency (retry safety): Hypothesis: duplicate writes on retry. Validate via idempotency-key header tests and outbox checks. Add idempotency-key support; tests validate it returns cached response and no duplicate outbox entries for replay.
- No outbox/saga (eventual reconciliation): Hypothesis: DB failures cause partial writes and lost updates. Validate by simulating write failures; index outbox entries are created for reconciliation.

**3.4 New System Design (Greenfield Replacement)**

Target state & principles:
- Service decomposition: Ranking API as a stateless service that performs ranking computation and then writes snapshots to a persistence layer; a separate reconciliation worker handles outbox replay.
- Idempotency: Accept `Idempotency-Key` header; the service caches responses tied to the key to provide idempotent semantics.
- Retry/backoff: Implement client-side retry patterns; server should use circuit breaker for writes to avoid cascading failures.
- Circuit breaker: Safeguard writes to DB; if writes fail repeatedly, short-circuit and return 503.
- Outbox pattern: On write failure, persist an outbox entry to ensure eventual consistency and replay.
- Saga / compensation: If a write partially succeeds, a compensating action is defined (e.g., mark previously written failed transaction entry and reverse); not fully implemented here, but design includes a reconciliation worker.
- Unified state machine & audit tracking: `request_id` per request; log lifecycle state transitions in common structured log format.

Architecture & data flow (ASCII diagram):

Service Consumer -> /rank endpoint -> RankingService (Compute -> Validate) -> Persistence layer (Write snapshot + Outbox) -> Worker picks outbox and writes onwards -> External DB / downstream

Key Interfaces / Schemas / Validation (JSON):
POST /rank
Request: JSON array of:
{
  "name": string, // non-empty
  "score": number, // 0 <= score <= 100, floats allowed
}

Response:
{
  "request_id": string, // UUID
  "rankings": [{"name": string, "score": number, "rank": int}],
}

Constraints: max request payload size: tunable (example 1k students); name string limited to 200 chars; score numeric between 0 and 100.

Idempotency: `Idempotency-Key` header string; server stores response under this key and returns persisted response on repeated calls.

Migration & Parallel Run (Cutover):
1. Deploy ranking-v2 as /rank-v2 or behind a flag.
2. Shadow traffic for correctness: duplicate requests (shadow) call v2 and results are compared; no production writes until verified.
3. Dual-write and dual-read pattern for state: if both systems write to DB, use an outbox and reconciler to detect divergence.
4. Backfill: Run one-time backfill by reading stored student snapshots and computing v2 ranking; store reconciliation reports.
5. Rollback: Re-enable legacy system and stop writes to new system; switch traffic back; ensure idempotency keys ensure no double writes.

**3.5 Testing & Acceptance (Dynamically Generated)**

Integration test cases derived from risks:

1) Correctness - competition ranking
- Target issue: tie handling and ranking ordering
- Preconditions: Service running; payload contains ties
- Steps: POST to /rank with ties payload
- Expected: Ranks follow competition ranking (e.g., 1,1,3)
- Observability: logs contain request_id; rankings in payload; outbox entries exist; response time < SLO

2) Idempotency - same Idempotency-Key should return same result and not duplicate writes
- Pre: Service running
- Steps: POST same payload twice with same Idempotency-Key
- Expected: both responses identical; outbox length corresponds to single logical write
- Observability: logs include idempotency key; metrics count duplicates

3) Retry + Backoff - transient DB error retries to success
- Pre: Service running; DB transient error simulated
- Steps: First call with DB failing; then simulate DB recovery and retry
- Expected: first attempt 500; subsequent attempt 200; outbox contains reconciliation entry
- Observability: log entries show exception, outbox entry creation, subsequent success

4) Circuit Breaker - repeated write failures trip circuit breaker and subsequent calls short-circuit with 503
- Pre: Service running; force persistent DB failure
- Steps: multiple requests until circuit opens
- Expected: after threshold, 503 is returned; logs show circuit open; on recovery calls succeed after reset
- Observability: breaker metadata events; counts of failure and recovery

5) Outbox/Saga - failed writes record outbox and background replay (idempotent) completes without duplication
- Pre: Service running with outbox; recovery path available
- Steps: write fails, outbox created; background worker replays outbox to persisted DB; verify no duplicate record duplication
- Expected: outbox entries cleared after replay; DB snapshot shows correct records only once
- Observability: outbox metrics, reconciliation logs with request IDs, final DB counts

Acceptance Criteria (Given/When/Then & SLOs):
- Given service receives valid request with `Idempotency-Key`, when the client retries, then response is idempotent and duplicates are avoided. SLO: 99.9% idempotency correctness.
- Given repeated DB failures, when failure count exceeds threshold, then circuit opens and service returns 503. SLO: Circuit opens within 5 failures; recovery time configurable.
- Given tie scenarios in student scores, when service computes rankings, then it applies competition ranking correctly (tests show pass).

Structured Logging Schema:
- request_id: UUID
- idempotency_key: optional string (mask if sensitive) - masked version if present
- user: optional identity field
- event: enum (received, computed, db_write, db_write_failed, outbox_enqueued, outbox_replayed, success, failure)
- reason: string
- duration_ms: numeric
- sensitive_fields_masked: boolean

Implementation: Implemented in `src` with FastAPI, InMemoryStore (store), circuit breaker, and outbox handling.

**One-click test fixture**
- Run `./run_tests.sh` to run the test suite and produce results under `results/test_results.txt`.

**Files added**
- src/ (core service)
- tests/ (integration tests)
- data/test_data.json
- logs/log_post.txt
- results/ (artifacts)
- run_tests.sh, run_all.sh, README.md, compare_report.md

**Notes & Next Steps**
- Replace in-memory store with a transactional DB and persistent outbox in production.
- Add metrics/monitoring (Prometheus/Grafana). Add distributed tracing for request lifecycle.
- Add authentication & rate limits.
- Add load/perf testing for p50/p95 SLA measurements.

**Appendix: Quick Commands**
- Setup: `python -m venv .venv; .venv/Scripts/activate; pip install -r requirements.txt`
- Run tests: `pytest -q` or `./run_tests.sh`
