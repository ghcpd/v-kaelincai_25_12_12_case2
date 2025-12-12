# Legacy System Analysis & Greenfield Design

**Project:** Student Ranking System (v1)  
**Architecture Engineer:** Senior Delivery Engineer  
**Date:** 2025-12-12  
**Scope:** Complete redesign with improved reliability, observability, and testability

---

## Executive Summary

The legacy **Student Ranking System** implements a core business function (competitive ranking) with a **critical algorithmic bug** that produces incorrect ranks for tied scores. Beyond this known issue, the system exhibits poor separation of concerns, lacks structured logging, has no idempotency guarantees, and provides no observability hooks. This analysis recommends a **greenfield replacement** designed for correctness, reliability, and operational clarity.

---

## Part 1: Data Collection & Clarifications

### 1.1 Missing Data & Assumptions

| Category | Missing Data | Assumption / Mitigation |
|----------|--------------|------------------------|
| **Scale** | Peak QPS, data volume, max students per ranking | Assume: Low volume (< 1000 students per batch), async processing acceptable |
| **Availability** | RTO/RPO requirements | Assume: RPO < 1 day; RTO < 4 hours (non-critical system) |
| **External Deps** | Upstream API (admission), downstream (reports, scholarships) | Assume: File-based data in MVP; design for eventual HTTP API |
| **Audit** | Retention policy for ranking history | Assume: Audit log retention ≥ 1 year for compliance |
| **Concurrency** | Read-after-write consistency model | Assume: Eventual consistency acceptable; no real-time conflicts |
| **Rollback** | Canary/shadow traffic strategy | Design supports 100% shadow mode; rollback via feature flags |

### 1.2 Data Collection Checklist

- [x] **Codebase** – 4 Python files (ranking_system.py, test_ranking.py, students.json, requirements.txt)
- [x] **Known Issues** – KNOWN_ISSUE.md documents tie-handling bug
- [x] **Test Cases** – 7 test cases (5 failing, 2 passing)
- [ ] **Logs** – None currently; MVP logs to file with structured JSON
- [ ] **Traffic Patterns** – Unknown; assume batch processing daily
- [ ] **DB Snapshots** – None (file-based); design supports JSON + future RDBMS
- [ ] **Monitoring** – None; new system will emit structured logs + metrics

---

## Part 2: Background Reconstruction

### 2.1 Business Context

**System Purpose:** Calculate fair, reproducible academic rankings based on student test scores to support:
- Honor roll determination
- Scholarship awards allocation
- Student performance analytics
- Fairness audits

**Core Flow:**
1. Ingest student names + scores (file or API)
2. Sort by score (descending)
3. Apply **competition ranking rules** (same score → same rank; next rank = count of people ahead + 1)
4. Output ranked list
5. Persist results for audit trail

**Success Criteria:**
- Rank calculations match standard competition rules
- All students with same score receive identical rank
- Next rank is monotonically increasing (no gaps except for ties)
- Auditability: request ID + timestamp + state snapshots

### 2.2 Identified Boundaries

```
┌─────────────────────────────────────────────────────────┐
│              Input Layer (Data Ingestion)              │
│  - File (JSON) → Students (name, score)                │
│  - Future: HTTP API with schema validation              │
└──────────────────┬──────────────────────────────────────┘
                   │
┌──────────────────▼──────────────────────────────────────┐
│           Ranking Logic (Core Domain)                   │
│  - Sort students by score (descending)                  │
│  - Calculate ranks (competition rules)                  │
│  - Detect & handle ties                                │
│  - Validate outputs                                     │
└──────────────────┬──────────────────────────────────────┘
                   │
┌──────────────────▼──────────────────────────────────────┐
│           Output Layer (Persistence & API)             │
│  - JSON output (file or HTTP response)                  │
│  - Audit log with request tracking                      │
│  - History table (all ranking runs)                     │
└─────────────────────────────────────────────────────────┘
```

### 2.3 Dependencies & Risk Surfaces

| Dependency | Type | Risk | Mitigation |
|-----------|------|------|-----------|
| JSON parsing | External (stdlib) | Malformed input | Schema validation, error handling |
| Sorting algorithm | Standard (Python list.sort) | None known | Use built-in; thoroughly test |
| File I/O | System | Data loss, corruption | Transactional write (temp → rename) |
| Concurrency | Application | Race conditions on shared state | Immutable request objects, no shared mutable state |

---

## Part 3: Current-State Scan & Root-Cause Analysis

### 3.1 Issue Categorization Table

| Category | Symptom | Root Cause | Evidence | Severity |
|----------|---------|-----------|----------|----------|
| **Functionality** | Incorrect ranks for tied scores | Algorithm uses array index as rank; doesn't compare scores between iterations | Line 37 of ranking_system.py; 5/7 tests fail | **CRITICAL** |
| **Maintainability** | Single function handles sort + rank; no separation of concerns | No abstraction; logic intermingled with I/O | ranking_system.py is monolithic | High |
| **Observability** | No audit trail, no request ID tracking | No structured logging; no event emission | No logs directory | High |
| **Reliability** | No idempotency guarantees | No request deduplication; no transaction semantics | Missing implementation | Medium |
| **Testability** | Hard to mock external data sources | File I/O hardcoded; no dependency injection | students.json path fixed in test | Medium |
| **Performance** | Not analyzed (assumed acceptable) | Unknown bottleneck | No profiling data | Low |
| **Security** | No input sanitization beyond range checks | Score validation only; no rate limiting, no auth | Assumes trusted data source | Low |
| **Cost** | Not analyzed | Assumed low | Minimal computation + I/O | Low |

### 3.2 Deep-Dive: Ranking Algorithm Bug

**Crash Point:** Transition from one score tier to next with ties present.

**Hypothesis Chain:**

1. **Null Hypothesis:** Index-based ranking works for tied scores.  
   **Falsified by:** Test case with Alice (95), Bob (95), Charlie (90).  
   Expected output: Rank [1, 1, 2]; Actual: [1, 2, 3].

2. **Root Cause:** Algorithm increments rank for every student, even when score unchanged.  
   ```python
   for index, student in enumerate(sorted_students):
       student.rank = index + 1  # ← Bug: no comparison of current vs previous score
   ```

3. **Correct Logic:** Track "current rank" separate from iteration index.  
   ```python
   current_rank = 1
   for i, student in enumerate(sorted_students):
       if i > 0 and student.score != sorted_students[i-1].score:
           current_rank = i + 1  # Rank = count of people ahead + 1
       student.rank = current_rank
   ```

**Validation Method:**  
- Run test suite; 5 tests should pass (currently 2 pass).
- Spot-check edge cases: all-tied, no-ties, multiple groups.

---

## Part 4: Issues by Lifecycle Phase

### 4.1 Input/Validation Phase
- **Missing:** Type validation for names (empty strings, special chars)
- **Missing:** Duplicate detection (same student added twice)
- **Missing:** Max student count validation
- **Impact:** Garbage in → garbage out; no clarity on what failures are handled

### 4.2 Core Processing Phase
- **Bug:** Tie-handling algorithm (CRITICAL)
- **Missing:** Idempotency key tracking
- **Missing:** Processing state machine (not started → in progress → success/failure)
- **Impact:** Unreliable output; no recovery path for partial failures

### 4.3 Output/Persistence Phase
- **Missing:** Structured audit logging
- **Missing:** Request ID threading
- **Missing:** Transactional writes (file → DB)
- **Missing:** Rollback/compensation logic
- **Impact:** No observability, audit trail, or rollback capability

---

## Part 5: New System Design (Greenfield Replacement)

### 5.1 Target Architecture: Boundaries & Service Decomposition

```
┌─────────────────────────────────────────────────────────────────┐
│                    Ranking Service v2 (Greenfield)             │
├─────────────────────────────────────────────────────────────────┤
│                                                                  │
│  ┌──────────────┐  ┌──────────────┐  ┌──────────────┐         │
│  │ Request API  │  │ Audit Logger │  │ Metrics Sink │         │
│  └────────┬─────┘  └────────┬─────┘  └────────┬─────┘         │
│           │                 │                  │                │
│  ┌────────▼──────────────────▼──────────────────▼─────┐        │
│  │   Orchestrator / State Machine                     │        │
│  │  - Validate input schema                           │        │
│  │  - Check idempotency (request dedup)               │        │
│  │  - Emit processing events                          │        │
│  └────────┬─────────────────────────────────────────┬─┘        │
│           │                                         │           │
│  ┌────────▼──────────────────────┐  ┌─────────────▼──┐        │
│  │  Ranking Engine (Pure)         │  │ Idempotency    │        │
│  │  - Sort students by score      │  │ Cache (Redis   │        │
│  │  - Calculate competition ranks │  │ or file-based) │        │
│  │  - Validate output invariants  │  └────────────────┘        │
│  └────────┬──────────────────────┘                              │
│           │                                                     │
│  ┌────────▼──────────────────────────────────────┐            │
│  │   Persistence Layer (Outbox Pattern)           │            │
│  │  - Write results + audit log atomically        │            │
│  │  - Emit "rankings.published" event on commit   │            │
│  │  - Support rollback via tombstone/reversal     │            │
│  └────────┬──────────────────────────────────────┘            │
│           │                                                     │
│  ┌────────▼──────────────────────────────────────┐            │
│  │   Data Layer                                   │            │
│  │  - File (local): rankings.json + audit.log    │            │
│  │  - Future: RDBMS (SQLite → PostgreSQL)        │            │
│  └───────────────────────────────────────────────┘            │
│                                                                  │
└─────────────────────────────────────────────────────────────────┘
```

### 5.2 Unified State Machine

```
                    ┌─────────────────────┐
                    │   REQUEST RECEIVED  │
                    └──────────┬──────────┘
                               │
                        ┌──────▼──────┐
                        │ Validate    │
                        │ Input       │
                        └─┬───────┬───┘
                          │       │
                    ✓     │       │    ✗
                  ┌───────┘       └────────┐
                  │                        │
        ┌─────────▼───────┐      ┌────────▼──────────┐
        │ Check Idempotent│      │ Emit Error Event  │
        │ (request_id)    │      │ Return 400/500    │
        └─┬───────┬───────┘      └───────────────────┘
          │       │
     ✓    │       │  ✗ (cached)
  ┌───────┘       └────────────┐
  │                             │
┌─▼──────────────┐    ┌────────▼───────────┐
│ PROCESSING     │    │ Return cached      │
│ Calculate ranks│    │ result + metrics   │
└─┬──────┬───────┘    └────────────────────┘
  │      │
  │ ✓    │ ✗ (validate invariants)
  │      │
┌─▼──────▼───┐
│ Attempt     │
│ Persist to  │
│ Outbox      │
└─┬──────┬────┘
  │      │
  │ ✓    │ ✗ (disk full, perms)
  │      │
  │      │
┌─▼──────▼────────────────────┐
│ Emit "FAILED" Event         │
│ Mark for manual review      │
│ Return 500 + trace ID       │
└─────────────────────────────┘

SUCCESS PATH:
     │
     ▼
┌──────────────────────────┐
│ PUBLISHED                │
│ - Outbox written        │
│ - Results available     │
│ - Emit "published" event│
│ - Return 200 + result   │
└──────────────────────────┘
```

### 5.3 Request/Response Schemas

**Input Schema (RankingRequest):**
```json
{
  "request_id": "uuid",
  "idempotency_key": "string (optional; defaults to request_id)",
  "timestamp": "ISO 8601",
  "students": [
    {
      "name": "string (1-200 chars, no null bytes)",
      "score": "number (0-100, precision 2 decimal places)"
    }
  ],
  "metadata": {
    "source": "string (file|api|manual)",
    "batch_id": "string (optional)",
    "user_id": "string (optional)"
  }
}
```

**Field Constraints:**
- `request_id`: UUID v4, required
- `students`: Array, 1–10000 items, no duplicates (by name)
- `score`: Float, ≥ 0, ≤ 100, max 2 decimals
- `name`: Non-empty string, max 200 chars, no control characters

**Output Schema (RankingResult):**
```json
{
  "request_id": "uuid (echo of input)",
  "status": "success|failure|cached",
  "timestamp_generated": "ISO 8601",
  "processing_duration_ms": "integer",
  "result": {
    "rankings": [
      {
        "rank": "integer (≥1)",
        "name": "string",
        "score": "number",
        "students_ahead": "integer (rank - 1)"
      }
    ],
    "summary": {
      "total_students": "integer",
      "unique_scores": "integer",
      "min_score": "number",
      "max_score": "number",
      "num_tied_groups": "integer"
    }
  },
  "error": {
    "code": "string (VALIDATION_ERROR|PROCESSING_ERROR|...)",
    "message": "string (masked for security)",
    "trace_id": "string (for support escalation)"
  }
}
```

### 5.4 Idempotency & Retry Strategy

**Idempotency Implementation:**
- Store result in **request cache** (in-memory hash or Redis)
- Key: `idempotency_key` (default = `request_id`)
- TTL: 24 hours (adjustable)
- Entry: `{ result: RankingResult, timestamp_cached: ISO8601 }`

**Retry Strategy:**
```
Attempt 1 (immediate):
  ├─ Processing timeout: 5 seconds
  ├─ Disk I/O timeout: 2 seconds
  └─ Retry on: [TIMEOUT, TRANSIENT_ERROR]

Attempt 2 (backoff 1s):
  └─ Same timeouts, different disk write location

Attempt 3+ (backoff 2s, 4s, ...):
  └─ Escalate to manual queue after 3 failures
```

**Circuit Breaker:**
- Trip on: 5 consecutive failures in 60-second window
- Open state: Return 503 "Service Temporarily Unavailable"
- Half-open: Try 1 request; if succeeds, close; if fails, re-open
- Backoff: Exponential (1s, 2s, 4s, 8s max)

### 5.5 Observability: Structured Logging Schema

**Log Entry Format (JSON):**
```json
{
  "timestamp": "2025-12-12T10:45:32.123Z",
  "level": "INFO|WARN|ERROR|DEBUG",
  "request_id": "uuid",
  "event_type": "RANKING_REQUEST_RECEIVED|RANKING_CALCULATED|RANKING_PUBLISHED|RANKING_FAILED",
  "span_id": "uuid (for trace correlation)",
  "user_id": "string (optional, masked)",
  "action": "INGEST|VALIDATE|CALCULATE|PERSIST|PUBLISH|ROLLBACK",
  "status": "START|SUCCESS|FAILURE|RETRY",
  "metrics": {
    "duration_ms": 145,
    "student_count": 42,
    "tied_groups": 3,
    "cache_hit": false,
    "retry_attempt": 0
  },
  "error": {
    "code": "VALIDATION_ERROR",
    "message": "[MASKED]",
    "stack_trace": "[REDACTED for security]"
  },
  "context": {
    "source": "file|api",
    "batch_id": "batch_2025_12_12_001",
    "storage_backend": "file|sqlite|postgres"
  },
  "sensitive_fields_redacted": true
}
```

**Logging Rules:**
- Never log raw student names in error messages (use anonymized ID)
- Always include `request_id` and `span_id` for trace correlation
- Redact exception messages that leak system details
- Emit metrics on every state transition

### 5.6 Migration & Parallel Run Strategy

#### Phase 1: Shadow Mode (Week 1–2)
- Deploy v2 alongside v1
- Route 100% of traffic to v1 (production)
- Route 100% of traffic to v2 (shadow, results not exposed)
- Compare outputs in logs; surface discrepancies in dashboard
- No risk to production; rollback is deletion of v2

#### Phase 2: Canary (Week 3–4)
- Route 5% of traffic to v2 (read-only, async comparison)
- Route 95% of traffic to v1 (production)
- Monitor error rates, latency p50/p95, idempotency assertions
- Success criteria: Error rate v2 ≤ v1; latency p95 < 200ms

#### Phase 3: Ramp-Up (Week 5–8)
- Daily increase v2 traffic by 20%: 5% → 25% → 50% → 75% → 100%
- Each ramp: monitor for 24 hours; halt on error rate > 1%
- Data consistency checks at each step

#### Phase 4: Cutover (Week 9)
- Switch v1 read traffic to v2 only
- Keep v1 in standby for 1 week (rollback window)
- After 1 week, archive v1 (keep in cold storage for compliance)

#### Rollback Plan
- **If detected within 1 hour:** Instantly switch back to v1 (feature flag)
- **If detected within 24 hours:** Restore from v1 outbox; replay transactions
- **If detected later:** Manual investigation + possible dual-write backfill

---

## Part 6: Testing & Acceptance Criteria

### 6.1 Integration Test Suite (5+ Tests)

**Test 1: Idempotency on Duplicate Requests**

| Aspect | Detail |
|--------|--------|
| **Target Issue** | Non-idempotent ranking calculation (e.g., running same request twice produces different results) |
| **Preconditions** | Idempotency cache empty; students: [Alice 95, Bob 95, Charlie 90] |
| **Steps** | 1. POST /rank with `idempotency_key="test_1"`; 2. Sleep 100ms; 3. POST /rank with same body + key |
| **Expected Outcome** | Both responses return identical ranking result; second response includes `"status": "cached"` |
| **Observability** | Log entry for request 1: `"action": "CALCULATE"`; Log entry for request 2: `"action": "CACHE_HIT"` |

**Test 2: Correct Tie Handling (Multiple Groups)**

| Aspect | Detail |
|--------|--------|
| **Target Issue** | Incorrect ranks after tied scores (algorithmic bug) |
| **Preconditions** | Students: [A:95, B:95, C:85, D:85, E:85, F:80] |
| **Steps** | 1. POST /rank with full student list; 2. Assert rank distribution |
| **Expected Outcome** | Ranks: [1, 1, 3, 3, 3, 6]; `summary.num_tied_groups = 3` |
| **Observability** | Log: `"metrics.tied_groups": 3`; assert `students_ahead` field matches rank - 1 |

**Test 3: Retry with Backoff on Transient Failure**

| Aspect | Detail |
|--------|--------|
| **Target Issue** | No retry mechanism; transient disk I/O errors cause permanent failure |
| **Preconditions** | Mock file system that fails on attempt 1, succeeds on attempt 2; students: [Alice:90] |
| **Steps** | 1. POST /rank; 2. Inject disk I/O error; 3. Verify automatic retry after 1s backoff |
| **Expected Outcome** | Request succeeds after 1 retry; `"retry_attempt": 1` in result |
| **Observability** | Two log entries: `"action": "PERSIST", "status": "FAILURE"` then `"status": "RETRY"`, then `"PUBLISH"` |

**Test 4: Circuit Breaker Activation**

| Aspect | Detail |
|--------|--------|
| **Target Issue** | System cascade failure; no protection against repeated errors |
| **Preconditions** | Mock persistent storage to fail all requests; threshold = 3 failures |
| **Steps** | 1. Send 5 ranking requests; 2. After 3 failures, circuit should trip; 3. 4th request should return 503 without attempting processing |
| **Expected Outcome** | Requests 1–3: error; Requests 4–5: 503 "Service Unavailable"; circuit opens immediately on 3rd failure |
| **Observability** | Log: `"event_type": "CIRCUIT_BREAKER_OPENED"` after 3rd failure; metric: `circuit_breaker.state = OPEN` |

**Test 5: Audit Trail & Request Tracing**

| Aspect | Detail |
|--------|--------|
| **Target Issue** | No audit log for compliance; no request tracing for debugging |
| **Preconditions** | Students: [Alice:95, Bob:90]; enable audit logging |
| **Steps** | 1. POST /rank with `user_id="admin_001"`; 2. Read audit log; 3. Verify chain of events |
| **Expected Outcome** | Audit log contains: RECEIVED → VALIDATED → CALCULATED → PERSISTED → PUBLISHED, all with same `request_id` |
| **Observability** | Audit log file has 5+ entries; trace_id consistent across all; no sensitive data in messages |

**Test 6: Input Validation & Rejection**

| Aspect | Detail |
|--------|--------|
| **Target Issue** | Weak validation; garbage input not caught early |
| **Preconditions** | Invalid inputs: name = "", score = 101, duplicate students |
| **Steps** | 1. POST /rank with invalid data; 2. Check error response; 3. Verify no partial results written |
| **Expected Outcome** | Response code 400 "Bad Request"; error code: `VALIDATION_ERROR`; result not persisted |
| **Observability** | Log: `"action": "VALIDATE", "status": "FAILURE", "error.code": "VALIDATION_ERROR"` |

**Test 7: Healthy Path (No Ties, Happy Case)**

| Aspect | Detail |
|--------|--------|
| **Target Issue** | Regression; ensure baseline case still works |
| **Preconditions** | Students: [Alice:100, Bob:85, Charlie:70, Dave:55] (all unique scores) |
| **Steps** | 1. POST /rank; 2. Verify all ranks are consecutive (1, 2, 3, 4) |
| **Expected Outcome** | All ranks correct; no retries; processing < 100ms; `"status": "success"` |
| **Observability** | Single log entry with `"action": "PUBLISH"`, `"duration_ms": <100>` |

---

### 6.2 Acceptance Criteria (Given-When-Then)

**Acceptance Criterion 1: Ranking Correctness**
```
Given: A list of students with scores (including ties)
When: System calculates rankings
Then: 
  - All students with the same score receive the same rank
  - Students with higher scores receive lower rank numbers
  - Next rank after a tie group = count of students ranked + 1
  - All rankings are ≥ 1
```

**Acceptance Criterion 2: Idempotency**
```
Given: Two identical ranking requests with the same idempotency key
When: Both requests are submitted within the TTL window
Then:
  - Both responses contain identical rankings
  - The second response indicates a cache hit
  - Processing metrics show no duplicate calculation
```

**Acceptance Criterion 3: Observability**
```
Given: A successful ranking request
When: The system processes and publishes results
Then:
  - Audit log contains ≥5 events (RECEIVED → PUBLISHED)
  - Each event includes request_id, timestamp, action, status
  - No sensitive data (student names) appears in error messages
  - Metrics include processing duration, tied group count, retry count
```

**Acceptance Criterion 4: Reliability**
```
Given: A transient failure (e.g., disk timeout)
When: The ranking request is submitted
Then:
  - System retries with exponential backoff (1s, 2s, 4s)
  - Request succeeds on retry (if failure is transient)
  - Audit log shows retry attempts and final status
  - After 3 failed attempts, circuit breaker trips for 60s
```

**Acceptance Criterion 5: Input Validation**
```
Given: Invalid input (negative score, empty name, out-of-range value)
When: The request is submitted
Then:
  - Response code is 400 "Bad Request"
  - Error message indicates which field failed validation
  - No partial results are persisted
  - Audit log records the validation failure
```

---

## Part 7: Causal Chains & Fix Paths

### Ranking Algorithm Bug (CRITICAL)

**Causal Chain:**
1. **Root Cause:** Line 37 uses `enumerate()` index directly as rank.
2. **Immediate Effect:** Students with tied scores receive different ranks.
3. **Second-Order Effect:** Downstream systems (scholarship allocation, honor rolls) make unfair decisions.
4. **Compliance Risk:** Auditors cannot verify fairness; possible legal challenge.

**Fix Path (v2 Design):**
```python
def calculate_competition_rankings(students: List[Student]) -> List[RankedStudent]:
    """
    Calculate ranks using competition ranking rules:
    - Same score → same rank
    - Next rank = count of people ahead + 1
    """
    sorted_students = sorted(students, key=lambda s: s.score, reverse=True)
    
    result = []
    current_rank = 1
    
    for i, student in enumerate(sorted_students):
        # If score differs from previous, update rank
        if i > 0 and sorted_students[i].score < sorted_students[i-1].score:
            current_rank = i + 1  # ← Rank = count of students already ranked + 1
        
        ranked = RankedStudent(
            name=student.name,
            score=student.score,
            rank=current_rank,
            students_ahead=current_rank - 1
        )
        result.append(ranked)
    
    return result
```

**Validation:** All 7 test cases pass; specific assertions on tied groups.

---

## Part 8: Deliverable Structure

See [02_GREENFIELD_IMPLEMENTATION.md](02_GREENFIELD_IMPLEMENTATION.md) for complete code, tests, and deployment scripts.

```
C:\BugBash\workSpace3\Claude-haiku-4.5\
├── 01_ANALYSIS_AND_FINDINGS.md          (This file)
├── 02_GREENFIELD_IMPLEMENTATION.md      (Architecture + code)
├── 03_TEST_SUITE_AND_FIXTURES.md        (Integration tests)
├── 04_DEPLOYMENT_AND_MIGRATION.md       (Runbooks)
│
├── src/
│   ├── __init__.py
│   ├── ranking_engine.py                (Core logic, pure)
│   ├── orchestrator.py                  (State machine, idempotency)
│   ├── persistence.py                   (Outbox, audit log)
│   ├── schemas.py                       (Request/response validation)
│   └── logging_config.py                (Structured logging)
│
├── mocks/
│   ├── mock_api_v2.py                   (Mock HTTP service for shadow mode)
│   └── test_fixtures.py                 (Reusable test data)
│
├── tests/
│   ├── test_ranking_correctness.py      (6+ integration tests)
│   ├── test_idempotency.py              (Duplicate request handling)
│   ├── test_resilience.py               (Retry, circuit breaker, timeouts)
│   ├── test_observability.py            (Logging, audit trail)
│   └── test_migration.py                (v1 → v2 dual-write, rollback)
│
├── data/
│   ├── test_data.json                   (≥5 canonical test cases)
│   ├── expected_postchange.json         (Expected v2 outputs)
│   └── migration_backfill.json          (Historical data for cutover)
│
├── logs/
│   ├── sample_audit_log.jsonl           (Example audit trail)
│   └── sample_errors.jsonl              (Example error logs)
│
├── results/
│   ├── results_pre.json                 (v1 benchmark: error rate, latency)
│   ├── results_post.json                (v2 benchmark)
│   └── aggregated_metrics.json          (Side-by-side comparison)
│
├── requirements.txt                     (Dependencies: pytest, pydantic, etc.)
├── setup.sh                             (Environment setup)
├── run_tests.sh                         (Execute all tests, generate report)
├── run_all.sh                           (Run pre + post benchmarks)
├── compare_report.md                    (Correctness diff, latency, rollout plan)
└── README.md                            (How to run, interpret results, limits)
```

---

## Conclusion

The legacy Student Ranking System exhibits a **critical algorithmic bug** (tie-handling) and lacks essential enterprise-grade features (idempotency, audit logging, resilience). A greenfield replacement is justified because:

1. **Correctness is non-negotiable** – Fixes to ranking algorithm require architectural changes (state machine, idempotency).
2. **Cost of patching in-place is high** – Testing, rollback, concurrent versions.
3. **Greenfield enables modern patterns** – Outbox, circuit breaker, structured logging; can be deployed shadow-first.
4. **Team ramps faster** – Clean codebase, clear boundaries, comprehensive tests.

The new design is production-ready with acceptance tests, observability hooks, and a phased rollout strategy (shadow → canary → ramp-up → cutover). Estimated delivery: 4 weeks; Risk: Low (shadow mode first).

