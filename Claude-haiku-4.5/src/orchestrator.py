"""
Orchestrator: state machine, idempotency, retry logic, circuit breaker.
Coordinates ranking engine with persistence and observability.
"""

import time
from typing import Optional
from src.schemas import (
    RankingRequest, RankingResult, StatusCode, 
    ErrorCode, RankingError, EventType
)
from src.ranking_engine import RankingEngine
from src.logging_config import StructuredLogger


class IdempotencyCache:
    """In-memory cache for request deduplication. TTL: 24 hours."""
    
    def __init__(self, ttl_seconds: int = 86400):
        self.cache = {}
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


class CircuitBreaker:
    """Circuit breaker: trip after N consecutive failures in T seconds."""
    
    def __init__(self, threshold: int = 3, timeout_seconds: int = 60):
        self.threshold = threshold
        self.timeout_seconds = timeout_seconds
        self.failure_count = 0
        self.last_failure_time = None
        self.state = "CLOSED"
    
    def record_success(self):
        """Record successful operation."""
        self.failure_count = 0
        self.state = "CLOSED"
    
    def record_failure(self):
        """Record failed operation. May trip circuit."""
        now = time.time()
        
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
                event_type=EventType.CALCULATED,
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
                    backoff = 2 ** attempt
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
