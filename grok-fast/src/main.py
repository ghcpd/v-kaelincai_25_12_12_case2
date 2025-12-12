"""
Greenfield Ranking System API
Appointment-focused ranking with proper tie handling and resilience patterns
"""

import uuid
from datetime import datetime
from typing import List, Optional
import structlog
from fastapi import FastAPI, HTTPException, Request
from pydantic import BaseModel, Field, validator
import redis
import tenacity
from tenacity import retry, stop_after_attempt, wait_exponential

# Configure structured logging
structlog.configure(
    processors=[
        structlog.stdlib.filter_by_level,
        structlog.stdlib.add_logger_name,
        structlog.stdlib.add_log_level,
        structlog.stdlib.PositionalArgumentsFormatter(),
        structlog.processors.TimeStamper(fmt="iso"),
        structlog.processors.StackInfoRenderer(),
        structlog.processors.format_exc_info,
        structlog.processors.UnicodeDecoder(),
        structlog.processors.JSONRenderer()
    ],
    context_class=dict,
    logger_factory=structlog.stdlib.LoggerFactory(),
    wrapper_class=structlog.stdlib.BoundLogger,
    cache_logger_on_first_use=True,
)

logger = structlog.get_logger()

# Redis for idempotency (in production, use proper DB)
try:
    redis_client = redis.Redis(host='localhost', port=6379, decode_responses=True)
    redis_client.ping()  # Test connection
    redis_available = True
    logger.info("Redis connection established")
except redis.ConnectionError:
    logger.warning("Redis not available, using in-memory fallback")
    redis_client = None
    redis_available = False

# In-memory fallback for idempotency
idempotency_store = {}

app = FastAPI(title="Greenfield Ranking System", version="2.0.0")

# Models
class StudentCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=100)
    score: float = Field(..., ge=0, le=100)
    request_id: str = Field(..., description="Idempotency key")

    @validator('name')
    def name_must_be_valid(cls, v):
        if not v.replace(' ', '').isalnum():
            raise ValueError('Name must contain only letters, numbers, and spaces')
        return v

class StudentResponse(BaseModel):
    id: str
    name: str
    score: float
    rank: Optional[int]
    status: str
    created_at: datetime
    updated_at: datetime

class RankingResponse(BaseModel):
    rankings: List[StudentResponse]
    total_students: int
    calculated_at: datetime

# In-memory storage (replace with DB in production)
students_db = {}

# Business Logic
class RankingEngine:
    @staticmethod
    def calculate_competition_rankings(students: List[dict]) -> List[dict]:
        """Calculate rankings using standard competition ranking"""
        if not students:
            return []

        # Sort by score descending
        sorted_students = sorted(students, key=lambda s: s['score'], reverse=True)

        current_rank = 1
        people_count = 0
        prev_score = None

        for student in sorted_students:
            people_count += 1
            if student['score'] != prev_score:
                current_rank = people_count
            student['rank'] = current_rank
            prev_score = student['score']

        return sorted_students

# API Endpoints
@app.post("/students", response_model=StudentResponse)
@tenacity.retry(
    stop=stop_after_attempt(3),
    wait=wait_exponential(multiplier=1, min=4, max=10),
    reraise=True
)
async def add_student(student: StudentCreate, request: Request):
    """Add a student with idempotency"""
    logger.info("Adding student", request_id=student.request_id, name=student.name)

    # Check idempotency
    if redis_available:
        if redis_client.exists(f"idempotency:{student.request_id}"):
            existing_id = redis_client.get(f"idempotency:{student.request_id}")
            if existing_id in students_db:
                logger.info("Idempotent request detected", request_id=student.request_id)
                return StudentResponse(**students_db[existing_id])
    else:
        if student.request_id in idempotency_store and idempotency_store[student.request_id] in students_db:
            logger.info("Idempotent request detected", request_id=student.request_id)
            return StudentResponse(**students_db[idempotency_store[student.request_id]])

    # Create student
    student_id = str(uuid.uuid4())
    now = datetime.utcnow()

    student_data = {
        "id": student_id,
        "name": student.name,
        "score": student.score,
        "rank": None,
        "status": "active",
        "created_at": now,
        "updated_at": now
    }

    students_db[student_id] = student_data

    # Store idempotency key
    if redis_available:
        redis_client.setex(f"idempotency:{student.request_id}", 3600, student_id)
    else:
        idempotency_store[student.request_id] = student_id

    logger.info("Student added successfully", student_id=student_id)
    return StudentResponse(**student_data)

@app.get("/rankings", response_model=RankingResponse)
async def get_rankings():
    """Get current rankings"""
    logger.info("Calculating rankings", student_count=len(students_db))

    active_students = [s for s in students_db.values() if s['status'] == 'active']
    ranked_students = RankingEngine.calculate_competition_rankings(active_students)

    # Update ranks in DB
    for student in ranked_students:
        students_db[student['id']]['rank'] = student['rank']
        students_db[student['id']]['updated_at'] = datetime.utcnow()

    response = RankingResponse(
        rankings=[StudentResponse(**s) for s in ranked_students],
        total_students=len(ranked_students),
        calculated_at=datetime.utcnow()
    )

    logger.info("Rankings calculated", total_students=len(ranked_students))
    return response

@app.delete("/students/{student_id}")
async def remove_student(student_id: str):
    """Remove a student"""
    if student_id not in students_db:
        raise HTTPException(status_code=404, detail="Student not found")

    students_db[student_id]['status'] = 'inactive'
    students_db[student_id]['updated_at'] = datetime.utcnow()

    logger.info("Student removed", student_id=student_id)
    return {"message": "Student removed"}

@app.get("/health")
async def health_check():
    """Health check endpoint"""
    return {"status": "healthy", "timestamp": datetime.utcnow()}

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)