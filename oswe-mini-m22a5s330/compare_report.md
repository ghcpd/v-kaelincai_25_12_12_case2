Compare Report (pre/post change)

This is a template describing metrics to compare between legacy and new system during canary rollout.

Columns: test_case | legacy_status | new_status | p50_latency_old | p50_latency_new | p95_old | p95_new | errors_old | errors_new | retries | idempotency_violations

Rollout guidance:
- Start at 1% traffic -> 5% -> 25% -> 100%
- At each step, verify: p95_new <= p95_old * 1.25, error_rate_new <= error_rate_old + 0.1%, idempotency_violations == 0

Interpretation: if p95 or error_rate regresses, pause rollout and run reconciliation/audit.
