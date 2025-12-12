Project: Greenfield replacement for legacy appointment/ranking system

Purpose
- Capture analysis of the legacy system and provide a greenfield design + runnable test harness to validate key crash points (idempotency, retry/backoff, timeouts, circuit breaker, compensation/Saga/outbox).

Quickstart

1. Create a virtualenv and install dependencies:

   ./setup.sh

2. Run the test suite (one-click):

   ./run_tests.sh

Artifacts
- src/: runtime code (appointment service core)
- mocks/: mock external services (calendar)
- data/: test inputs and expected outputs
- tests/: integration tests that exercise key failure modes
- logs/: captured logs from test runs
- results/: results_post.json and timings
- design.md: architecture notes, root-cause analysis, migration plan

Contact
- Senior architecture and delivery engineer: See design.md for assumptions and data requests
