# Compare Report: Legacy vs Greenfield

Summary:
- Legacy system: Ranking bug - tie handling incorrect; uses index-based rank assignment.
- Greenfield (this project): Correct competition ranking and operational features like idempotency and circuit breaker.

Correctness:
- Legacy: Fails tests involving tied scores.
- Greenfield: Passes competition ranking tests.

Performance Metrics:
- p50 and p95 latency should be measured during load testing. Provide a testing harness if needed.

Rollout Strategy:
1. Deploy greenfield as a sidecar route behind a new endpoint /rank-v2.
2. Shadow traffic both endpoints; compare results and metrics.
3. Gradually shift clients or use feature flags to switch read vs. write.
4. Once validated, cutover reads and then writes, or implement dual-write and reconciler.

Rollback:
- Disable feature flag and revert traffic to legacy.
- Use reconciliation tools to eliminate duplicated writes.

Migration:
- Backfill historical state by replaying events using outbox or reconstructing ranking from students snapshots.

