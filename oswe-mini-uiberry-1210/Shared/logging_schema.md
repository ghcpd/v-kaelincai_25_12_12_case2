# Structured Logging Schema

All log lines are newline-delimited JSON (ndjson). Each entry MUST contain the following top-level fields:

- ts: ISO8601 timestamp in UTC (string)
- level: one of [DEBUG, INFO, WARN, ERROR]
- msg: short machine-friendly message id or description (string)
- meta: object with structured context (keys described below)

Example

{
  "ts": "2025-12-12T12:00:00",
  "level": "INFO",
  "msg": "request_received",
  "meta": {
    "request_id": "uuid",
    "idempotency_key": "client-provided-key-or-null",
    "client": {"ip": "1.2.3.4"},
    "count_students": 42
  }
}

Meta fields (recommended)
- request_id: unique per request (uuid)
- idempotency_key: client-supplied idempotency key when present
- event_id: outbox event id when applicable
- error: structured error object when level is WARN/ERROR: {"type": "ValueError", "message": "...", "stack": "..."}
- metrics: {"latency_ms": 123}

PII / Sensitive Data
- Student names are considered PII in many jurisdictions. Mask or redact when storing long-term logs unless explicitly required for audit.
- Recommended: do not log full student identifiers in public logs. Use hashed identifiers when needed for troubleshooting.

Masking example (pseudocode)
- name -> mask: keep first char and last char, replace middle with asterisks: Li Ming -> L**g

Retention & privacy
- Keep logs for operational debugging (30 days) and high-fidelity audit logs (90 days) if required by compliance.
