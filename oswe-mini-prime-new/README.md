# Ranking Service V2 - Greenfield Replacement

This repo is a greenfield design and runtime for a robust "Ranking Service" designed to replace a legacy grading ranking system. It focuses on reliability, idempotency, correct competition ranking, and operational readiness.

Architecture:
- FastAPI app provides POST /rank endpoint
- Competition ranking algorithm for ties (standard competition ranking: equal ranks share the same number and the next rank is index+1)
- In-memory store emulates DB + outbox (for demonstration)
- Simple circuit breaker to prevent hammering the DB on failures
- Idempotency key handling for safe retries

Run:
- Install dependencies: `pip install -r requirements.txt`
- Run tests: `pytest -q`
- Run the service locally (uvicorn): `uvicorn src.app:app --reload`

Design notes:
- Logging includes request_id and idempotency key
- Outbox entries are stored and can be replayed by background workers (reconciliation)
- Tests include basic ranking correctness, idempotency, retry support and circuit breaker behavior

Limitations:
- In-memory store is not durable; replace with a real DB for production
- Outbox is simplistic; production should use persistent queuing or transactional outbox
- Circuit breaker is simplistic, for demo only

See `compare_report.md` for migration and rollout guidance.
