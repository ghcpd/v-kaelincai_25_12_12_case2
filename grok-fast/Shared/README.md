# Greenfield Replacement for Student Ranking System

## 3.1 Clarification & Data Collection

### Missing Data/Assumptions
- **Legacy System State**: The provided codebase appears to have a corrected implementation, but documentation describes a functional bug in ranking calculation for tied scores. Assuming the legacy system exhibits the bug as documented (using array indices as ranks, causing non-consecutive ranks after ties).
- **Business Context**: Limited information on usage scale, performance requirements, or integration points. Assuming small-scale school system with <1000 students.
- **Appointment Scenario Mapping**: The ranking system is analogous to appointment scheduling where "ranks" represent priority slots. Tied scores represent simultaneous appointments, requiring proper slot assignment.
- **Data Sources**: No external APIs, databases, or logs provided. Assuming in-memory operation with JSON input/output.
- **Non-Functional Requirements**: No specified SLAs for latency, throughput, or reliability. Assuming real-time calculation for small datasets.

### Collection Checklist
- [x] Codebase analysis (completed)
- [ ] System logs (not available - assume no logging in legacy)
- [ ] Traffic patterns (not available - assume batch processing)
- [ ] Database snapshots (not applicable - in-memory system)
- [ ] API usage metrics (not available - no APIs documented)
- [ ] Error reports/incident history (not available - synthetic bug scenario)
- [ ] Performance benchmarks (not available - assume <1s for <100 students)

## 3.2 Background Reconstruction (Model Output)

### Legacy Business Context
The system manages student grade rankings for academic institutions, determining scholarship eligibility and honor roll placements. The core business value is fair rank assignment based on academic performance, with ties handled according to standard competition ranking rules (same score = same rank, next rank = people ahead + 1).

### Core Flows
1. **Data Ingestion**: Students added with names and scores (0-100)
2. **Validation**: Score bounds checking
3. **Ranking Calculation**: Sort by score descending, assign ranks with proper tie handling
4. **Output Generation**: Ranked list in dictionary format

### Boundaries & Dependencies
- **System Boundaries**: Standalone Python application, no external services
- **Dependencies**: Python 3.8+, pytest for testing
- **Data Flow**: Input → Validation → Calculation → Output (no persistence)

### Uncertainties
- Scale requirements (current: small batch, unknown future needs)
- Integration points (current: standalone, unknown API requirements)
- Performance constraints (current: no metrics, unknown latency requirements)
- Appointment mapping: How ranking translates to appointment slots (time-based vs priority-based)

## 3.3 Current-State Scan & Root-Cause Analysis

### Identified Issues

| Category | Symptom | Likely Root Cause | Evidence / Needed Evidence |
|----------|---------|-------------------|---------------------------|
| Functionality | Incorrect ranking for tied scores (non-consecutive ranks) | Algorithm uses array index +1 as rank instead of tracking people ahead | Code analysis shows `student.rank = index + 1` without tie detection |
| Maintainability | Bug-prone ranking logic embedded in single method | No separation of concerns, complex state tracking in loop | Monolithic calculate_rankings method |
| Reliability | No error handling for edge cases | Missing validation for empty lists, single student | No tests for edge cases |
| Performance | O(n log n) sort + O(n) assignment (acceptable for small n) | Inefficient for large datasets if scale increases | No performance tests |
| Security | No input sanitization beyond score bounds | Potential issues with malicious names/scores | Basic validation only |
| Cost | In-memory only, no persistence | Data loss on restart, no scalability | No database integration |

### High-Priority Issue Analysis

**Primary Issue: Incorrect Tie Handling**
- **Hypothesis Chain**: Algorithm fails to detect score equality → continues incrementing rank → violates competition ranking rules → unfair scholarship assignments
- **Validation Methods**: Unit tests with tie scenarios, manual verification against expected outputs
- **Fix Path**: Implement proper competition ranking with score comparison and rank tracking

## 3.4 New System Design (Greenfield Replacement)

### Target State
- **Capability Boundaries**: RESTful API for student/appointment management, proper ranking calculation, idempotent operations
- **Service Decomposition**: 
  - API Layer (Flask/FastAPI)
  - Business Logic (ranking engine)
  - Data Layer (in-memory with optional persistence)
- **Unified State Machine**: Appointment lifecycle: requested → scheduled → confirmed/cancelled
- **Resilience Patterns**:
  - Idempotency: Request IDs prevent duplicate processing
  - Retry: Exponential backoff for transient failures
  - Timeout: 30s for calculations, 5s for API calls
  - Circuit Breaker: Fail fast after 3 consecutive failures

### Architecture & Data Flow

```
[Client] → [API Gateway] → [Ranking Service]
                    ↓
[Validation] → [Business Logic] → [Persistence]
                    ↓
[Response] ← [Error Handling] ← [Monitoring]
```

**ASCII Diagram:**

```
┌─────────────────┐    ┌─────────────────┐    ┌─────────────────┐
│   Client API    │───▶│  Validation &  │───▶│  Ranking Engine │
│  (JSON/HTTP)    │    │   Business      │    │  (Competition   │
└─────────────────┘    │   Logic         │    │   Ranking)      │
                       └─────────────────┘    └─────────────────┘
                                │                        │
                                ▼                        ▼
                       ┌─────────────────┐    ┌─────────────────┐
                       │   Persistence   │    │   Response      │
                       │  (Optional DB)  │◀───│   Generation    │
                       └─────────────────┘    └─────────────────┘
```

### Key Interfaces & Schemas

**Student/Appointment Schema:**
```json
{
  "id": "string (UUID)",
  "name": "string (1-100 chars)",
  "score": "number (0-100)",
  "rank": "integer (optional)",
  "status": "enum: requested|scheduled|confirmed|cancelled",
  "created_at": "datetime",
  "updated_at": "datetime"
}
```

**API Endpoints:**
- `POST /students` - Add student (idempotent with request_id)
- `GET /rankings` - Get ranked list
- `DELETE /students/{id}` - Remove student

**Validation Rules:**
- name: required, string, 1-100 chars, no special chars
- score: required, number, 0-100 inclusive
- id: UUID format
- request_id: for idempotency

### Migration & Parallel Run
**Greenfield Context**: No existing production system to migrate from. The "legacy" is the buggy implementation.

**Parallel Run Strategy**:
- Deploy new system alongside old
- Route 10% traffic to new system for shadow testing
- Compare outputs for correctness
- Gradual rollout: 10% → 50% → 100%

**Rollback Plan**:
- Feature flags to disable new logic
- Database backup before migration
- Automated rollback scripts

## 3.5 Testing & Acceptance

### Integration Tests

1. **Idempotency Test**
   - Target: Duplicate request handling
   - Preconditions: Student "Alice" with score 95 exists
   - Steps: POST same student twice with same request_id
   - Expected: Second request returns existing record, no duplicates
   - Observability: Log shows "duplicate request_id detected"

2. **Retry with Backoff Test**
   - Target: Transient failure recovery
   - Preconditions: Mock database timeout
   - Steps: POST student, trigger timeout, verify retry
   - Expected: Success after 3 retries with exponential delay
   - Observability: Metrics show retry_count=3, backoff_times

3. **Timeout Propagation Test**
   - Target: Request timeout handling
   - Preconditions: Slow calculation (>30s)
   - Steps: POST large dataset, wait for timeout
   - Expected: 408 Timeout response, circuit breaker opens
   - Observability: Logs show "calculation timeout", circuit state=open

4. **Circuit Breaker Test**
   - Target: Failure isolation
   - Preconditions: 3 consecutive failures
   - Steps: Trigger failures, attempt request
   - Expected: Immediate failure without processing
   - Observability: Metrics show circuit_breaker_tripped

5. **Compensation/Saga Test**
   - Target: Transaction rollback
   - Preconditions: Multi-step ranking update
   - Steps: Partial failure in batch update
   - Expected: All changes rolled back
   - Observability: Saga logs show compensation executed

6. **Audit/Reconciliation Test**
   - Target: Data consistency
   - Preconditions: Known good state
   - Steps: Process transactions, reconcile
   - Expected: All records match expected state
   - Observability: Audit log shows all changes

7. **Healthy Path Test**
   - Target: Normal operation
   - Preconditions: Valid students
   - Steps: Add students, get rankings
   - Expected: Correct ranks with proper tie handling
   - Observability: Success metrics incremented

### Acceptance Criteria
- **Functional**: All ranking calculations correct per competition rules
- **Performance**: <100ms for <100 students, <1s for <1000
- **Reliability**: 99.9% uptime, <0.1% error rate
- **Resilience**: Zero data loss, automatic recovery from failures</content>
<parameter name="filePath">c:\BugBash\workSpace2\Shared\README.md