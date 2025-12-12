"""Integration-style tests for the v2 RankingService.

These tests exercise crash points and risks described in the analysis:
- idempotency
- retry with backoff
- timeout/circuit-breaker behavior
- outbox transactional delivery and reconciliation
- correctness on tie-handling

The tests are designed to be fast and deterministic by using small backoff factors and mock notifiers.
"""
import json
import os
import time
import tempfile

import pytest

from src.ranking_v2 import RankingService, NotifierClient, compute_rankings_payload, DEFAULT_OUTBOX_FILE, IDEMPOTENCY_STORE_FILE
from mocks.external_notifier import build_notifier


ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
DATA_DIR = os.path.join(ROOT, "data")
RESULTS_DIR = os.path.join(ROOT, "results")


def _ensure_clean():
    # remove persisted state between tests to ensure isolation
    for path in (DEFAULT_OUTBOX_FILE, IDEMPOTENCY_STORE_FILE):
        try:
            os.remove(path)
        except Exception:
            pass


@pytest.fixture(autouse=True)
def clean_workspace():
    _ensure_clean()
    # ensure directories exist
    os.makedirs(os.path.join(ROOT, "logs"), exist_ok=True)
    os.makedirs(RESULTS_DIR, exist_ok=True)
    yield
    _ensure_clean()


def load_test_cases():
    path = os.path.join(DATA_DIR, "test_data.json")
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)["cases"]


def load_expected():
    path = os.path.join(DATA_DIR, "expected_postchange.json")
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def test_01_healthy_path_and_correctness():
    """Healthy path: ranking correctness for canonical cases (dense/competition selectable).

    Target issue: incorrect ranking logic for ties.
    Preconditions: none
    Steps: run each case through RankingService (competition)
    Expected: ranks match expected_postchange.json
    Observability: metrics updated, logs written
    """
    cases = load_test_cases()
    expected = load_expected()

    svc = RankingService(ranking_mode=expected.get("ranking_mode", "competition"))

    results = {}
    for c in cases:
        out = svc.process_request(c["students"], idempotency_key=None, notify=False)
        ranks = [s["rank"] for s in out["result"]]
        results[c["id"]] = ranks

    # verify expected
    for e in expected["cases"]:
        assert results[e["id"]] == e["expected_ranks"]

    # write results artifact
    with open(os.path.join(RESULTS_DIR, "results_post.json"), "w", encoding="utf-8") as f:
        json.dump({"results": results, "metrics": svc.metrics}, f, ensure_ascii=False, indent=2)


def test_02_idempotency_and_one_time_delivery():
    """Idempotency: repeated requests with same idempotency_key must be deduped and not produce duplicate outbox deliveries.

    Target issue: missing idempotency keys leading to duplicate downstream effects
    Preconditions: notifier is flaky but will succeed on first attempt
    Steps:
      - inject a notifier that records calls
      - call process_request twice with same idempotency key
    Expected:
      - second call returns same result
      - notifier called at most once
    Observability: idempotent_hits metric increments
    """
    svc = RankingService(ranking_mode="competition")

    # build a notifier that succeeds immediately
    calls = {"count": 0}

    def counting_send(event, timeout=1.0):
        calls["count"] += 1
        return True

    svc.notifier = NotifierClient(counting_send)

    students = [{"name": "Alice", "score": 95}, {"name": "Bob", "score": 95}, {"name": "Charlie", "score": 90}]
    key = "idem-123"

    first = svc.process_request(students, idempotency_key=key, notify=True)
    second = svc.process_request(students, idempotency_key=key, notify=True)

    assert first["result"] == second["result"]
    # notifier called only once (delivery from first call)
    assert calls["count"] == 1
    assert svc.metrics["idempotent_hits"] == 1


def test_03_retry_with_backoff_and_eventual_delivery():
    """Retry with backoff: notifier fails transiently then succeeds.

    Target issue: transient downstream failures should be retried and eventually succeed
    Preconditions: notifier fails first 2 attempts
    Steps: process request with notifier that fails twice then succeeds
    Expected: final delivery succeeds and outbox is empty
    Observability: retries metric > 0, notifier_failures > 0
    """
    svc = RankingService(ranking_mode="competition")

    # flaky notifier: fail 2 times then succeed
    flaky = build_notifier(mode="flaky", fail_times=2)
    svc.notifier = NotifierClient(flaky)

    students = [{"name": "A", "score": 95}, {"name": "B", "score": 90}]

    out = svc.process_request(students, idempotency_key=None, notify=True, timeout=0.5, max_retries=5, backoff_factor=0.001)

    # after process_request, outbox should be empty (delivered)
    assert svc.outbox == []
    assert svc.metrics["retries"] >= 1
    assert svc.metrics["notifier_failures"] >= 1


def test_04_timeout_and_circuit_breaker_behavior():
    """Timeout and circuit breaker: persistent timeouts should open the circuit and prevent further calls.

    Target issue: slow downstream causes timeouts and cascading failures
    Preconditions: notifier always delays beyond timeout
    Steps:
      - set notifier to delayed mode
      - make repeated process_request calls
    Expected:
      - notifier fails and circuit opens
      - further deliveries are short-circuited (RuntimeError 'circuit_open')
      - outbox retains events for later reconciliation
    Observability: notifier_failures increments, outbox non-empty
    """
    svc = RankingService(ranking_mode="competition")

    delayed = build_notifier(mode="delayed")
    # configure circuit breaker to open quickly for test
    from src.ranking_v2 import CircuitBreaker, NotifierClient

    cb = CircuitBreaker(failure_threshold=1, recovery_seconds=2)
    svc.notifier = NotifierClient(delayed, cb=cb)

    students = [{"name": "X", "score": 50}]

    # attempt 1: will fail and leave event in outbox
    out1 = svc.process_request(students, idempotency_key=None, notify=True, timeout=0.01, max_retries=1, backoff_factor=0.001)
    assert len(svc.outbox) >= 1

    # attempt 2: circuit should be open and notifier.call short-circuited
    out2 = svc.process_request(students, idempotency_key=None, notify=True, timeout=0.01, max_retries=1, backoff_factor=0.001)

    # outbox grew because deliveries short-circuited
    assert len(svc.outbox) >= 2


def test_05_outbox_flush_reconciliation_and_compensation():
    """Compensation/outbox: events left in outbox are flushed once notifier recovers.

    Target issue: incomplete deliveries leave system in inconsistent state
    Preconditions: notifier initially down, events persisted in outbox
    Steps:
      - process requests while notifier is failing (leave events in outbox)
      - swap notifier to healthy implementation
      - call flush_outbox
    Expected:
      - flush_outbox returns success for outstanding events
      - outbox empty after flush
    Observability: logs show delivery
    """
    svc = RankingService(ranking_mode="competition")

    # notifier that always fails (simulate outage)
    def always_fail(event, timeout=1.0):
        raise RuntimeError("down")

    svc.notifier = NotifierClient(always_fail)

    # create two requests that will queue events
    for i in range(2):
        svc.process_request([{"name": f"U{i}", "score": 70 + i}], idempotency_key=None, notify=True, timeout=0.01, max_retries=1, backoff_factor=0.001)

    assert len(svc.outbox) == 2

    # now fix notifier to immediate
    svc.notifier = NotifierClient(build_notifier(mode="immediate"))

    results = svc.flush_outbox(timeout=0.5, max_retries=3, backoff_factor=0.001)
    assert all(success for (_id, success) in results)
    assert svc.outbox == []

    # persist a final results artifact for CI
    metrics_path = os.path.join(RESULTS_DIR, "aggregated_metrics.json")
    with open(metrics_path, "w", encoding="utf-8") as f:
        json.dump({"metrics": svc.metrics, "outbox_after": len(svc.outbox)}, f, ensure_ascii=False, indent=2)
