from fastapi import FastAPI, Request, Header, HTTPException
from fastapi.responses import JSONResponse
from typing import List, Dict, Optional
import uuid
import time
import logging

from .ranking_service import build_ranking_from_payload
from .store import store
from .circuit import breaker

app = FastAPI(title="Ranking Service V2 - Greenfield")

logger = logging.getLogger("ranking_v2")
handler = logging.StreamHandler()
formatter = logging.Formatter("%(asctime)s - %(request_id)s - %(idempotency_key)s - %(levelname)s - %(message)s")
handler.setFormatter(formatter)
logger.addHandler(handler)
logger.setLevel(logging.INFO)


@app.middleware("http")
async def add_request_context(request: Request, call_next):
    request_id = str(uuid.uuid4())
    idempotency_key = request.headers.get("Idempotency-Key", "")
    # Attach context to request state for log formatter
    request.state.request_id = request_id
    request.state.idempotency_key = idempotency_key

    # Wrap logger to include context
    extra = {"request_id": request_id, "idempotency_key": idempotency_key}
    try:
        response = await call_next(request)
        return response
    except Exception as e:
        logger.exception("Unhandled exception", extra=extra)
        raise


@app.post("/rank")
async def rank_students(payload: List[Dict], request: Request, idempotency_key: Optional[str] = Header(None)):
    """Accepts a JSON array of students with name and score, returns competition ranking.

    Adds a simple idempotency behavior using Idempotency-Key header.
    Writes students to a simple in-memory store and appends to outbox.
    """
    extra = {"request_id": request.state.request_id, "idempotency_key": request.state.idempotency_key}

    # Basic validation
    if not isinstance(payload, list):
        logger.info("Invalid payload: not a list", extra=extra)
        raise HTTPException(status_code=400, detail="Payload must be a list of {name,score}")

    for item in payload:
        if 'name' not in item or 'score' not in item:
            logger.info("Invalid payload item", extra=extra)
            raise HTTPException(status_code=400, detail="Each item must have name and score")

    # Idempotency simple store
    if idempotency_key:
        if idempotency_key in store.meta:
            logger.info("Idempotent replay: returning cached result", extra=extra)
            return JSONResponse(content=store.meta[idempotency_key])

    # Compute rankings
    try:
        ranked = build_ranking_from_payload(payload)
    except Exception as e:
        logger.exception("Ranking computation failed", extra=extra)
        raise HTTPException(status_code=500, detail=str(e))

    # Persist student snapshot and outbox
    if breaker.is_open():
        logger.info("Circuit breaker open, refusing writes", extra=extra)
        raise HTTPException(status_code=503, detail="Service unavailable (circuit open)")

    try:
        store.write_students(ranked)
        breaker.record_success()
    except Exception as e:
        logger.exception("DB write failed", extra=extra)
        breaker.record_failure()
        # Ensure we persist an outbox entry for reconciliation
        store.outbox.append({"type": "students_write", "payload": ranked, "timestamp": time.time(), "failed": True})
        raise HTTPException(status_code=500, detail="DB write failed")

    response = {"request_id": request.state.request_id, "rankings": ranked}

    if idempotency_key:
        store.meta[idempotency_key] = response

    logger.info("Rank computed and stored", extra=extra)
    return JSONResponse(content=response)
