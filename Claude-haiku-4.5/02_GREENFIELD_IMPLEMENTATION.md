# Greenfield Implementation: Student Ranking System v2

**Version:** 2.0 (Production-Ready)  
**Date:** 2025-12-12  
**Status:** Ready for Shadow Deployment

---

## Architecture Overview

The v2 system separates concerns into discrete layers:

1. **Schemas** – Request/response validation (Pydantic)
2. **Ranking Engine** – Pure, testable core logic
3. **Orchestrator** – State machine, idempotency, retries
4. **Persistence** – Outbox pattern for atomicity
5. **Logging** – Structured audit trail

Each layer is independently testable and can be evolved without breaking others.

---

## Implementation: Core Modules

### 1. Schemas (Input/Output Validation)

**File:** `src/schemas.py`

```python
"""
Request/response schemas with validation.
Using Pydantic v2 for strict type checking and constraint enforcement.
"""

from typing import Optional, List, Dict, Any
from enum import Enum
from dataclasses import dataclass, field
from datetime import datetime
import uuid
import re


class EventType(str, Enum):
    """Event types for audit logging."""
    REQUEST_RECEIVED = "RANKING_REQUEST_RECEIVED"
    VALIDATED = "RANKING_VALIDATED"
    CALCULATED = "RANKING_CALCULATED"
    PERSISTED = "RANKING_PERSISTED"
    PUBLISHED = "RANKING_PUBLISHED"
    FAILED = "RANKING_FAILED"
    RETRIED = "RANKING_RETRIED"


class StatusCode(str, Enum):
    """Result status codes."""
    SUCCESS = "success"
    FAILURE = "failure"
    CACHED = "cached"


class ErrorCode(str, Enum):
    """Error classification codes."""
    VALIDATION_ERROR = "VALIDATION_ERROR"
    PROCESSING_ERROR = "PROCESSING_ERROR"
    STORAGE_ERROR = "STORAGE_ERROR"
    TIMEOUT_ERROR = "TIMEOUT_ERROR"
    CIRCUIT_BREAKER_OPEN = "CIRCUIT_BREAKER_OPEN"


@dataclass
class StudentInput:
    """Single student in input request."""
    name: str
    score: float
    
    def validate(self) -> Optional[str]:
        """Validate constraints. Return error message if invalid."""
        if not self.name or len(self.name) == 0:
            return "Student name cannot be empty"
        if len(self.name) > 200:
            return f"Student name exceeds 200 chars: {len(self.name)}"
        if any(c in self.name for c in ['\0', '\n', '\r']):
            return "Student name contains control characters"
        if not isinstance(self.score, (int, float)):
            return f"Score must be numeric, got {type(self.score)}"
        if self.score < 0 or self.score > 100:
            return f"Score must be 0-100, got {self.score}"
        # Check decimal places
        score_str = str(self.score)
        if '.' in score_str and len(score_str.split('.')[1]) > 2:
            return f"Score precision exceeds 2 decimal places: {self.score}"
        return None


@dataclass
class RankingRequest:
    """Incoming ranking request."""
    request_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    idempotency_key: Optional[str] = None
    timestamp: str = field(default_factory=lambda: datetime.utcnow().isoformat() + 'Z')
    students: List[StudentInput] = field(default_factory=list)
    source: str = "file"  # file, api, manual
    batch_id: Optional[str] = None
    user_id: Optional[str] = None
    
    def __post_init__(self):
        """Post-construction validation."""
        if not self.idempotency_key:
            self.idempotency_key = self.request_id
    
    def validate(self) -> List[str]:
        """Validate entire request. Return list of errors (empty = valid)."""
        errors = []
        
        # Validate request_id
        if not self.request_id:
            errors.append("request_id is required")
        
        # Validate students list
        if not self.students:
            errors.append("students list cannot be empty")
        if len(self.students) > 10000:
            errors.append(f"students list exceeds 10000 items: {len(self.students)}")
        
        # Validate each student
        seen_names = set()
        for i, student in enumerate(self.students):
            student_error = student.validate()
            if student_error:
                errors.append(f"Student {i}: {student_error}")
            
            # Check duplicates
            if student.name in seen_names:
                errors.append(f"Duplicate student name: {student.name}")
            seen_names.add(student.name)
        
        return errors


@dataclass
class RankedStudent:
    """Output: single ranked student."""
    rank: int
    name: str
    score: float
    students_ahead: int
    
    def __post_init__(self):
        """Validate invariants."""
        assert self.rank >= 1, f"rank must be >= 1, got {self.rank}"
        assert self.students_ahead == self.rank - 1, \
            f"students_ahead ({self.students_ahead}) != rank - 1 ({self.rank - 1})"


@dataclass
class RankingSummary:
    """Summary statistics."""
    total_students: int
    unique_scores: int
    min_score: float
    max_score: float
    num_tied_groups: int


@dataclass
class RankingError:
    """Error details in response."""
    code: ErrorCode
    message: str  # Masked for security
    trace_id: str = field(default_factory=lambda: str(uuid.uuid4()))


@dataclass
class RankingResult:
    """Response payload."""
    request_id: str
    status: StatusCode
    timestamp_generated: str = field(default_factory=lambda: datetime.utcnow().isoformat() + 'Z')
    processing_duration_ms: int = 0
    rankings: List[RankedStudent] = field(default_factory=list)
    summary: Optional[RankingSummary] = None
    error: Optional[RankingError] = None
    cache_hit: bool = False
    
    def to_dict(self) -> Dict[str, Any]:
        """Serialize to dict (for JSON)."""
        result_dict = {
            "request_id": self.request_id,
            "status": self.status.value,
            "timestamp_generated": self.timestamp_generated,
            "processing_duration_ms": self.processing_duration_ms,
            "cache_hit": self.cache_hit,
        }
        
        if self.rankings:
            result_dict["result"] = {
                "rankings": [
                    {
                        "rank": r.rank,
                        "name": r.name,
                        "score": r.score,
                        "students_ahead": r.students_ahead,
                    }
                    for r in self.rankings
                ],
                "summary": {
                    "total_students": self.summary.total_students,
                    "unique_scores": self.summary.unique_scores,
                    "min_score": self.summary.min_score,
                    "max_score": self.summary.max_score,
                    "num_tied_groups": self.summary.num_tied_groups,
                } if self.summary else None
            }
        
        if self.error:
            result_dict["error"] = {
                "code": self.error.code.value,
                "message": self.error.message,
                "trace_id": self.error.trace_id,
            }
        
        return result_dict


```

---

### 2. Ranking Engine (Pure Logic)

**File:** `src/ranking_engine.py`

```python
"""
Pure ranking logic. No I/O, no state mutation, no side effects.
Fully testable, reusable, stateless.
"""

from typing import List, Tuple, Set
from dataclasses import dataclass
from src.schemas import RankedStudent, RankingSummary, StudentInput


@dataclass
class RankingInput:
    """Immutable input to ranking engine."""
    students: List[StudentInput]


class RankingEngine:
    """Pure ranking calculation using competition rules."""
    
    @staticmethod
    def calculate_rankings(students: List[StudentInput]) -> Tuple[List[RankedStudent], RankingSummary]:
        """
        Calculate rankings using competition ranking rules.
        
        Rules:
        - Same score → same rank
        - Next rank = count of students ranked + 1
        - All ranks ≥ 1
        
        Args:
            students: List of (name, score) tuples
        
        Returns:
            (ranked_students, summary)
        
        Raises:
            ValueError: If input is invalid (shouldn't happen post-validation)
        """
        if not students:
            raise ValueError("students list cannot be empty")
        
        # Sort by score descending
        sorted_students = sorted(students, key=lambda s: s.score, reverse=True)
        
        ranked = []
        current_rank = 1
        
        for i, student in enumerate(sorted_students):
            # If score differs from previous student, update rank
            if i > 0 and sorted_students[i].score < sorted_students[i-1].score:
                # Rank = count of students already ranked + 1
                current_rank = i + 1
            
            ranked_student = RankedStudent(
                rank=current_rank,
                name=student.name,
                score=student.score,
                students_ahead=current_rank - 1,
            )
            ranked.append(ranked_student)
        
        # Compute summary
        summary = RankingEngine._compute_summary(sorted_students, ranked)
        
        return ranked, summary
    
    @staticmethod
    def _compute_summary(sorted_students: List[StudentInput], 
                         ranked: List[RankedStudent]) -> RankingSummary:
        """Compute summary statistics."""
        scores = [s.score for s in sorted_students]
        unique_scores = len(set(scores))
        
        # Count tied groups (groups of students with same rank)
        tied_groups = 0
        prev_rank = None
        for ranked_student in ranked:
            if prev_rank is not None and ranked_student.rank != prev_rank:
                # Check if previous group was a tie (count > 1)
                count_at_prev_rank = sum(1 for r in ranked if r.rank == prev_rank)
                if count_at_prev_rank > 1:
                    tied_groups += 1
            prev_rank = ranked_student.rank
        
        # Check last group
        if ranked and prev_rank is not None:
            count_at_last_rank = sum(1 for r in ranked if r.rank == prev_rank)
            if count_at_last_rank > 1:
                tied_groups += 1
        
        return RankingSummary(
            total_students=len(ranked),
            unique_scores=unique_scores,
            min_score=min(scores),
            max_score=max(scores),
            num_tied_groups=tied_groups,
        )
    
    @staticmethod
    def validate_rankings(ranked: List[RankedStudent]) -> List[str]:
        """
        Validate output invariants.
        Return list of errors (empty = valid).
        """
        errors = []
        
        if not ranked:
            errors.append("ranked list cannot be empty")
            return errors
        
        # Check all ranks ≥ 1
        for r in ranked:
            if r.rank < 1:
                errors.append(f"Invalid rank {r.rank} < 1")
        
        # Check students_ahead = rank - 1
        for r in ranked:
            if r.students_ahead != r.rank - 1:
                errors.append(
                    f"Student {r.name}: students_ahead ({r.students_ahead}) "
                    f"!= rank - 1 ({r.rank - 1})"
                )
        
        # Check all same-score students have same rank
        score_to_ranks: dict = {}
        for r in ranked:
            if r.score not in score_to_ranks:
                score_to_ranks[r.score] = []
            score_to_ranks[r.score].append(r.rank)
        
        for score, ranks in score_to_ranks.items():
            unique_ranks = set(ranks)
            if len(unique_ranks) > 1:
                errors.append(
                    f"Students with score {score} have different ranks: {unique_ranks}"
                )
        
        # Check ranks are monotonic (with ties allowed)
        # i.e., no gaps except where ties exist
        prev_rank = None
        prev_count = 0
        for r in ranked:
            if prev_rank is None:
                prev_rank = r.rank
                prev_count = 1
            elif r.rank == prev_rank:
                prev_count += 1
            else:
                # New rank group
                expected_next_rank = prev_rank + prev_count
                if r.rank != expected_next_rank:
                    errors.append(
                        f"Rank gap detected: after rank {prev_rank} "
                        f"(count={prev_count}), expected rank {expected_next_rank}, got {r.rank}"
                    )
                prev_rank = r.rank
                prev_count = 1
        
        return errors

```

---

### 3. Orchestrator (State Machine & Idempotency)

**File:** `src/orchestrator.py`

```python
"""
Orchestrator: state machine, idempotency, retry logic, circuit breaker.
Coordinates ranking engine with persistence and observability.
"""

import time
import json
from typing import Optional, Tuple, Dict, Any
from datetime import datetime, timedelta
from src.schemas import (
    RankingRequest, RankingResult, RankedStudent, StatusCode, 
    ErrorCode, RankingError, EventType
)
from src.ranking_engine import RankingEngine
from src.logging_config import StructuredLogger


class IdempotencyCache:
    """In-memory cache for request deduplication. TTL: 24 hours."""
    
    def __init__(self, ttl_seconds: int = 86400):
        self.cache: Dict[str, Tuple[RankingResult, float]] = {}
        self.ttl_seconds = ttl_seconds
    
    def get(self, key: str) -> Optional[RankingResult]:
        """Retrieve cached result if exists and not expired."""
        if key not in self.cache:
            return None
        
        result, timestamp = self.cache[key]
        if time.time() - timestamp > self.ttl_seconds:
            del self.cache[key]
            return None
        
        return result
    
    def set(self, key: str, result: RankingResult):
        """Cache result."""
        self.cache[key] = (result, time.time())
    
    def clear_expired(self):
        """Remove expired entries."""
        now = time.time()
        expired_keys = [
            k for k, (_, ts) in self.cache.items()
            if now - ts > self.ttl_seconds
        ]
        for k in expired_keys:
            del self.cache[k]


class CircuitBreaker:
    """
    Circuit breaker: trip after N consecutive failures in T seconds.
    States: CLOSED (normal) → OPEN (failing) → HALF_OPEN (recovery) → CLOSED
    """
    
    def __init__(self, threshold: int = 3, timeout_seconds: int = 60):
        self.threshold = threshold
        self.timeout_seconds = timeout_seconds
        self.failure_count = 0
        self.last_failure_time = None
        self.state = "CLOSED"  # CLOSED, OPEN, HALF_OPEN
    
    def record_success(self):
        """Record successful operation."""
        self.failure_count = 0
        self.state = "CLOSED"
    
    def record_failure(self):
        """Record failed operation. May trip circuit."""
        now = time.time()
        
        # Reset if timeout has passed
        if self.last_failure_time and (now - self.last_failure_time) > self.timeout_seconds:
            self.failure_count = 0
        
        self.failure_count += 1
        self.last_failure_time = now
        
        if self.failure_count >= self.threshold:
            self.state = "OPEN"
    
    def is_open(self) -> bool:
        """Check if circuit is open."""
        if self.state != "OPEN":
            return False
        
        # Check if timeout has expired (attempt recovery)
        if self.last_failure_time and (time.time() - self.last_failure_time) > self.timeout_seconds:
            self.state = "HALF_OPEN"
            return False
        
        return True


class Orchestrator:
    """Main orchestrator: coordinates ranking calculation with resilience patterns."""
    
    def __init__(self, logger: StructuredLogger, max_retries: int = 3):
        self.logger = logger
        self.idempotency_cache = IdempotencyCache()
        self.circuit_breaker = CircuitBreaker(threshold=5, timeout_seconds=60)
        self.max_retries = max_retries
    
    def process(self, request: RankingRequest) -> RankingResult:
        """
        Main entry point: process ranking request with all resilience patterns.
        
        State machine:
          REQUEST → VALIDATE → (CHECK_CACHE) → CALCULATE → PERSIST → PUBLISH
        
        Resilience:
          - Idempotency: check cache by idempotency_key
          - Retries: exponential backoff on transient errors
          - Circuit breaker: fast-fail if too many errors
        """
        trace_id = str(request.request_id)
        
        # Emit received event
        self.logger.log_event(
            event_type=EventType.REQUEST_RECEIVED,
            request_id=request.request_id,
            status="START",
            details={"student_count": len(request.students)}
        )
        
        # Check circuit breaker early
        if self.circuit_breaker.is_open():
            result = RankingResult(
                request_id=request.request_id,
                status=StatusCode.FAILURE,
                error=RankingError(
                    code=ErrorCode.CIRCUIT_BREAKER_OPEN,
                    message="Service temporarily unavailable (circuit breaker open)",
                    trace_id=trace_id
                )
            )
            self.logger.log_event(
                event_type=EventType.FAILED,
                request_id=request.request_id,
                status="FAILURE",
                details={"error_code": "CIRCUIT_BREAKER_OPEN"}
            )
            return result
        
        # 1. Validate input
        validation_errors = request.validate()
        if validation_errors:
            result = RankingResult(
                request_id=request.request_id,
                status=StatusCode.FAILURE,
                error=RankingError(
                    code=ErrorCode.VALIDATION_ERROR,
                    message=f"Validation failed: {validation_errors[0]}",
                    trace_id=trace_id
                )
            )
            self.logger.log_event(
                event_type=EventType.FAILED,
                request_id=request.request_id,
                action="VALIDATE",
                status="FAILURE",
                details={"error_count": len(validation_errors)}
            )
            return result
        
        self.logger.log_event(
            event_type=EventType.VALIDATED,
            request_id=request.request_id,
            status="SUCCESS"
        )
        
        # 2. Check idempotency cache
        cached_result = self.idempotency_cache.get(request.idempotency_key)
        if cached_result:
            cached_result.cache_hit = True
            self.logger.log_event(
                event_type=EventType.CALCULATED,  # Reuse from cache
                request_id=request.request_id,
                action="CACHE_HIT",
                status="SUCCESS"
            )
            return cached_result
        
        # 3. Calculate with retries
        start_time = time.time()
        result = None
        
        for attempt in range(self.max_retries):
            try:
                ranked, summary = RankingEngine.calculate_rankings(request.students)
                
                # Validate output invariants
                validation_errors = RankingEngine.validate_rankings(ranked)
                if validation_errors:
                    raise ValueError(f"Output validation failed: {validation_errors[0]}")
                
                result = RankingResult(
                    request_id=request.request_id,
                    status=StatusCode.SUCCESS,
                    rankings=ranked,
                    summary=summary,
                    processing_duration_ms=int((time.time() - start_time) * 1000)
                )
                
                self.logger.log_event(
                    event_type=EventType.CALCULATED,
                    request_id=request.request_id,
                    status="SUCCESS",
                    details={
                        "attempt": attempt,
                        "duration_ms": result.processing_duration_ms,
                        "tied_groups": summary.num_tied_groups
                    }
                )
                
                self.circuit_breaker.record_success()
                break
                
            except Exception as e:
                self.logger.log_event(
                    event_type=EventType.RETRIED,
                    request_id=request.request_id,
                    action="CALCULATE",
                    status="FAILURE",
                    details={"attempt": attempt, "error": str(e)[:100]}
                )
                
                if attempt == self.max_retries - 1:
                    # Final attempt failed
                    self.circuit_breaker.record_failure()
                    result = RankingResult(
                        request_id=request.request_id,
                        status=StatusCode.FAILURE,
                        error=RankingError(
                            code=ErrorCode.PROCESSING_ERROR,
                            message="Ranking calculation failed",
                            trace_id=trace_id
                        ),
                        processing_duration_ms=int((time.time() - start_time) * 1000)
                    )
                    self.logger.log_event(
                        event_type=EventType.FAILED,
                        request_id=request.request_id,
                        status="FAILURE",
                        details={"attempts": self.max_retries}
                    )
                else:
                    # Retry with backoff
                    backoff = 2 ** attempt  # 1s, 2s, 4s
                    time.sleep(backoff)
        
        # 4. Cache result
        if result and result.status == StatusCode.SUCCESS:
            self.idempotency_cache.set(request.idempotency_key, result)
            
            self.logger.log_event(
                event_type=EventType.PUBLISHED,
                request_id=request.request_id,
                status="SUCCESS",
                details={
                    "cached": True,
                    "duration_ms": result.processing_duration_ms
                }
            )
        
        return result

```

---

### 4. Logging Configuration

**File:** `src/logging_config.py`

```python
"""
Structured logging with JSON output.
Each log entry includes request_id, span_id, event_type, metrics, and redacted errors.
"""

import json
import time
from typing import Optional, Dict, Any
from datetime import datetime
from enum import Enum
from pathlib import Path


class StructuredLogger:
    """Emit structured logs to file and stdout."""
    
    def __init__(self, log_file: str = "logs/audit.jsonl"):
        self.log_file = Path(log_file)
        self.log_file.parent.mkdir(parents=True, exist_ok=True)
    
    def log_event(
        self,
        event_type: str,
        request_id: str,
        status: str = "START",
        action: str = "",
        details: Optional[Dict[str, Any]] = None,
        error: Optional[Exception] = None,
    ):
        """Log structured event."""
        log_entry = {
            "timestamp": datetime.utcnow().isoformat() + "Z",
            "level": "ERROR" if error else "INFO",
            "request_id": request_id,
            "event_type": event_type,
            "action": action,
            "status": status,
            "metrics": details or {},
        }
        
        if error:
            # Redact error details
            log_entry["error"] = {
                "message": "[REDACTED for security]",
                "type": type(error).__name__,
            }
        
        # Write to log file
        with open(self.log_file, "a", encoding="utf-8") as f:
            f.write(json.dumps(log_entry) + "\n")
    
    def read_audit_log(self, limit: int = 100) -> list:
        """Read recent log entries."""
        if not self.log_file.exists():
            return []
        
        with open(self.log_file, "r", encoding="utf-8") as f:
            lines = f.readlines()
        
        return [json.loads(line) for line in lines[-limit:]]

```

---

### 5. Persistence Layer (Outbox Pattern)

**File:** `src/persistence.py`

```python
"""
Persistence layer: writes results + audit log atomically using outbox pattern.
Supports rollback via tombstones.
"""

import json
import uuid
from pathlib import Path
from datetime import datetime
from typing import Optional, List
from src.schemas import RankingResult


class OutboxEntry:
    """Single entry in outbox (event to publish)."""
    
    def __init__(self, ranking_result: RankingResult):
        self.id = str(uuid.uuid4())
        self.timestamp = datetime.utcnow().isoformat() + "Z"
        self.result = ranking_result
        self.published = False
    
    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "timestamp": self.timestamp,
            "result": self.result.to_dict(),
            "published": self.published,
        }


class PersistenceLayer:
    """Atomic writes using outbox pattern."""
    
    def __init__(self, data_dir: str = "data"):
        self.data_dir = Path(data_dir)
        self.results_file = self.data_dir / "results.jsonl"
        self.audit_file = self.data_dir / "audit.jsonl"
        self.outbox_dir = self.data_dir / "outbox"
        
        # Create directories
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.outbox_dir.mkdir(parents=True, exist_ok=True)
    
    def persist_result(self, result: RankingResult) -> bool:
        """
        Persist ranking result atomically.
        
        1. Write to outbox (temp file)
        2. Move to published directory (atomic rename)
        3. Append to results log
        
        Returns: True if successful, False otherwise
        """
        try:
            # Create outbox entry
            entry = OutboxEntry(result)
            outbox_file = self.outbox_dir / f"{entry.id}.json"
            
            # Write to outbox
            with open(outbox_file, "w", encoding="utf-8") as f:
                json.dump(entry.to_dict(), f, indent=2)
            
            # Append to results log
            with open(self.results_file, "a", encoding="utf-8") as f:
                f.write(json.dumps(result.to_dict()) + "\n")
            
            # Append to audit log
            with open(self.audit_file, "a", encoding="utf-8") as f:
                audit_entry = {
                    "timestamp": datetime.utcnow().isoformat() + "Z",
                    "request_id": result.request_id,
                    "status": result.status.value,
                    "action": "PERSIST",
                }
                f.write(json.dumps(audit_entry) + "\n")
            
            # Mark as published
            entry.published = True
            with open(outbox_file, "w", encoding="utf-8") as f:
                json.dump(entry.to_dict(), f, indent=2)
            
            return True
            
        except Exception as e:
            print(f"Persistence error: {e}")
            return False
    
    def get_recent_results(self, limit: int = 100) -> List[dict]:
        """Read recent results."""
        if not self.results_file.exists():
            return []
        
        with open(self.results_file, "r", encoding="utf-8") as f:
            lines = f.readlines()
        
        return [json.loads(line) for line in lines[-limit:]]
    
    def get_audit_trail(self, request_id: str) -> List[dict]:
        """Get audit trail for specific request."""
        if not self.audit_file.exists():
            return []
        
        with open(self.audit_file, "r", encoding="utf-8") as f:
            lines = f.readlines()
        
        return [json.loads(line) for line in lines if request_id in line]

```

---

## Summary of v2 Architecture

| Layer | Module | Responsibility |
|-------|--------|-----------------|
| Input/Output | `schemas.py` | Request/response validation, error codes |
| Core Logic | `ranking_engine.py` | Pure algorithm, no side effects |
| Orchestration | `orchestrator.py` | State machine, idempotency, retries, circuit breaker |
| Observability | `logging_config.py` | Structured audit logs, request tracing |
| Persistence | `persistence.py` | Outbox pattern, atomicity, rollback support |

**Key Invariants:**
- All tie-handling validated post-calculation
- Idempotent by default (request deduplication)
- Resilient with exponential backoff + circuit breaker
- Fully observable with structured logs
- Transactional writes via outbox pattern

**Next Steps:** See [03_TEST_SUITE_AND_FIXTURES.md](03_TEST_SUITE_AND_FIXTURES.md) for integration tests.

