"""
Student Ranking System v2 - Greenfield Implementation
Core schema definitions and request/response validation.
"""

from typing import Optional, List, Dict, Any
from enum import Enum
from dataclasses import dataclass, field
from datetime import datetime
import uuid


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
    source: str = "file"
    batch_id: Optional[str] = None
    user_id: Optional[str] = None
    
    def __post_init__(self):
        """Post-construction validation."""
        if not self.idempotency_key:
            self.idempotency_key = self.request_id
    
    def validate(self) -> List[str]:
        """Validate entire request. Return list of errors (empty = valid)."""
        errors = []
        
        if not self.request_id:
            errors.append("request_id is required")
        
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
    message: str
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
