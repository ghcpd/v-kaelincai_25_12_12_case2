Greenfield replacement prototype for the Student Ranking System

Purpose
- Analyze the legacy `issue_project` and provide a greenfield replacement prototype with improved correctness, idempotency, outbox delivery, retry/backoff and circuit-breaker protections.

What's included
- src/ : v2 runtime implementation (local, testable)
- mocks/ : mock external notifier (immediate, flaky, delayed)
- data/ : canonical test inputs and expected outputs
- tests/ : integration-style pytest scenarios (idempotency, retries, circuit-breaker, outbox)
- logs/, results/ : test artifacts
- requirements.txt, setup.sh, run_tests.sh, run_all.sh

Quick start (Linux/macOS/Git-Bash on Windows)

1) Create virtualenv & install

```bash
./setup.sh
```

2) Run integration tests (one-click)

```bash
./run_tests.sh
```

3) Run full comparison (legacy + v2) - requires both projects to be present

```bash
./run_all.sh
```

Notes
- The v2 service implements `competition` ranking by default (standard competition ranking). The service is configurable to `dense` ranking via `RankingService(ranking_mode="dense")`.
- Tests and mocks are deterministic and fast; backoff factors are tuned small for CI.
