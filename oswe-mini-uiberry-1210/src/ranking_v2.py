"""v2 Ranking Service (greenfield replacement)

Key features implemented for the exercise:
- Configurable ranking mode: 'competition' (standard) or 'dense'
- Input validation
- Idempotency support (idempotency_key)
- Transactional outbox pattern (in-memory + persisted file)
- Retry with exponential backoff when delivering events to external notifier
- Circuit breaker protecting notifier
- Structured logging (simple file logger)

This is a self-contained runtime suitable for local integration tests.
"""
from __future__ import annotations

import json
import threading
import time
import uuid
from dataclasses import dataclass, asdict
from typing import List, Dict, Optional, Tuple, Callable


DEFAULT_OUTBOX_FILE = "data/outbox.json"
IDEMPOTENCY_STORE_FILE = "data/idempotency.json"
LOG_FILE = "logs/log_post.txt"


def _now_iso() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime())


class SimpleLogger:
    def __init__(self, path: str = LOG_FILE):
        self.path = path
        # ensure file exists
        try:
            with open(self.path, "a", encoding="utf-8"):
                pass
        except FileNotFoundError:
            # try to create directories
            import os

            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            with open(self.path, "a", encoding="utf-8"):
                pass

    def info(self, msg: str, **kwargs):
        self._write("INFO", msg, kwargs)

    def warn(self, msg: str, **kwargs):
        self._write("WARN", msg, kwargs)

    def error(self, msg: str, **kwargs):
        self._write("ERROR", msg, kwargs)

    def _write(self, level: str, msg: str, meta: dict):
        entry = {
            "ts": _now_iso(),
            "level": level,
            "msg": msg,
            "meta": meta,
        }
        with open(self.path, "a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")


logger = SimpleLogger()


@dataclass
class Student:
    name: str
    score: float
    rank: Optional[int] = None


class CircuitBreaker:
    """A tiny circuit breaker around a callable.

    - opens after `failure_threshold` consecutive failures
    - stays open for `recovery_seconds`
    - on open: calls are short-circuited
    """

    def __init__(self, failure_threshold: int = 3, recovery_seconds: int = 5):
        self.failure_threshold = failure_threshold
        self.recovery_seconds = recovery_seconds
        self._consecutive_failures = 0
        self._open_until = 0.0
        self._lock = threading.Lock()

    def call(self, func: Callable, *args, **kwargs):
        with self._lock:
            if time.time() < self._open_until:
                raise RuntimeError("circuit_open")

        try:
            result = func(*args, **kwargs)
        except Exception as ex:
            with self._lock:
                self._consecutive_failures += 1
                if self._consecutive_failures >= self.failure_threshold:
                    self._open_until = time.time() + self.recovery_seconds
                    logger.warn("circuit_opened", failure_count=self._consecutive_failures, open_until=self._open_until)
            raise
        else:
            with self._lock:
                self._consecutive_failures = 0
            return result


class NotifierClient:
    """Wrapper around an external notifier callable. The callable signature is
    func(event: dict, timeout: float) -> None and may raise exceptions.
    """

    def __init__(self, send_callable: Callable[[dict, float], None], cb: Optional[CircuitBreaker] = None):
        self.send = send_callable
        self.cb = cb or CircuitBreaker()

    def deliver(self, event: dict, timeout: float = 1.0):
        # Circuit breaker protected
        return self.cb.call(self.send, event, timeout)


class RankingService:
    def __init__(self, ranking_mode: str = "competition"):
        # ranking_mode: 'competition' (standard competition) or 'dense'
        if ranking_mode not in ("competition", "dense"):
            raise ValueError("ranking_mode must be 'competition' or 'dense'")
        self.mode = ranking_mode

        # in-memory stores used for tests; persisted files mimic durability
        self.outbox: List[dict] = self._load_json(DEFAULT_OUTBOX_FILE) or []
        self.idempotency: Dict[str, dict] = self._load_json(IDEMPOTENCY_STORE_FILE) or {}

        # notifier (injected or mocked in tests)
        self.notifier: Optional[NotifierClient] = None

        # metrics collected during processing
        self.metrics = {
            "requests": 0,
            "retries": 0,
            "notifier_failures": 0,
            "idempotent_hits": 0,
        }

    # ----- persistence helpers (lightweight for demo) -----
    def _load_json(self, path: str):
        try:
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return None

    def _persist_json(self, path: str, obj):
        import os

        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(obj, f, ensure_ascii=False, indent=2)

    def _persist_state(self):
        # persist outbox and idempotency for observability between runs
        self._persist_json(DEFAULT_OUTBOX_FILE, self.outbox)
        self._persist_json(IDEMPOTENCY_STORE_FILE, self.idempotency)

    # ----- core ranking algorithm -----
    def _compute_rankings(self, students: List[Student]) -> List[Student]:
        # validate and sort
        for s in students:
            if not isinstance(s.score, (int, float)) or s.score < 0 or s.score > 100:
                raise ValueError("score must be 0..100")

        sorted_students = sorted(students, key=lambda s: s.score, reverse=True)

        if self.mode == "dense":
            # dense ranking: ranks increase by 1 per distinct score
            rank = 1
            prev_score = None
            for s in sorted_students:
                if prev_score is None:
                    s.rank = rank
                elif s.score != prev_score:
                    rank += 1
                    s.rank = rank
                else:
                    s.rank = rank
                prev_score = s.score
        else:
            # competition ranking: rank = number of people ahead + 1
            # i.e., ties share same rank; next rank jumps by group size
            position = 0
            i = 0
            n = len(sorted_students)
            while i < n:
                # group by score
                score = sorted_students[i].score
                # find group size
                j = i
                while j < n and sorted_students[j].score == score:
                    j += 1
                group_size = j - i

                rank = position + 1
                for k in range(i, j):
                    sorted_students[k].rank = rank

                position += group_size
                i = j

        return sorted_students

    # ----- public processing API -----
    def process_request(self, students_payload: List[dict], idempotency_key: Optional[str] = None, notify: bool = True, timeout: float = 1.0, max_retries: int = 3, backoff_factor: float = 0.05) -> dict:
        """Process a ranking request.

        - students_payload: list of {name, score}
        - idempotency_key: optional client-supplied key to dedupe
        - notify: whether to emit an outbox event
        - timeout/max_retries/backoff_factor: controls notifier behavior (used by tests)

        Returns: {request_id, idempotency_key, rankings, outbox_event_id (if queued)}
        """
        self.metrics["requests"] += 1

        request_id = str(uuid.uuid4())

        # structured log
        logger.info("request_received", request_id=request_id, idempotency_key=idempotency_key, count_students=len(students_payload))

        # idempotency short-circuit
        if idempotency_key and idempotency_key in self.idempotency:
            self.metrics["idempotent_hits"] += 1
            prev = self.idempotency[idempotency_key]
            logger.info("idempotency_hit", request_id=request_id, idempotency_key=idempotency_key)
            return {"request_id": request_id, "idempotency_key": idempotency_key, "result": prev["result"], "outbox_event_id": prev.get("outbox_event_id")}

        # build Student objects
        students = [Student(s["name"], float(s["score"])) for s in students_payload]

        # compute rankings (may raise ValueError)
        ranked = self._compute_rankings(students)
        result = [asdict(s) for s in ranked]

        outbox_event_id = None
        if notify:
            # create outbox event simulating downstream notification (idempotent by event id)
            event = {
                "event_id": str(uuid.uuid4()),
                "ts": _now_iso(),
                "type": "rankings.computed",
                "payload": {"request_id": request_id, "rankings": result},
            }

            # append to outbox (transactional outbox pattern: write event before ack)
            self.outbox.append(event)
            outbox_event_id = event["event_id"]
            logger.info("outbox_queued", request_id=request_id, event_id=outbox_event_id)

            # persist state
            self._persist_state()

            # attempt to deliver immediately with retries
            if self.notifier is not None:
                attempt = 0
                while True:
                    try:
                        attempt += 1
                        if attempt > 1:
                            self.metrics["retries"] += 1
                        # call notifier with timeout
                        self.notifier.deliver(event, timeout=timeout)
                        # on success remove from outbox
                        self._remove_outbox_event(event["event_id"])
                        logger.info("outbox_delivered", event_id=event["event_id"], attempts=attempt)
                        break
                    except Exception as ex:
                        self.metrics["notifier_failures"] += 1
                        logger.warn("notifier_failure", event_id=event["event_id"], attempt=attempt, error=str(ex))
                        if attempt >= max_retries:
                            logger.error("notifier_giveup", event_id=event["event_id"], attempts=attempt)
                            break
                        # exponential backoff
                        sleep_for = backoff_factor * (2 ** (attempt - 1))
                        time.sleep(sleep_for)

                # persist state after attempts
                self._persist_state()

        # store idempotency result
        if idempotency_key:
            self.idempotency[idempotency_key] = {"result": result, "outbox_event_id": outbox_event_id}
            self._persist_state()

        logger.info("request_completed", request_id=request_id, idempotency_key=idempotency_key, outbox_event_id=outbox_event_id)

        return {"request_id": request_id, "idempotency_key": idempotency_key, "result": result, "outbox_event_id": outbox_event_id}

    def _remove_outbox_event(self, event_id: str):
        before = len(self.outbox)
        self.outbox = [e for e in self.outbox if e["event_id"] != event_id]
        after = len(self.outbox)
        if before != after:
            logger.info("outbox_event_removed", event_id=event_id)

    # utility: flush outbox (deliver outstanding events)
    def flush_outbox(self, timeout: float = 1.0, max_retries: int = 5, backoff_factor: float = 0.05) -> List[Tuple[str, bool]]:
        results = []
        for event in list(self.outbox):
            event_id = event["event_id"]
            success = False
            attempt = 0
            while attempt < max_retries:
                attempt += 1
                try:
                    if self.notifier is None:
                        raise RuntimeError("no_notifier")
                    self.notifier.deliver(event, timeout=timeout)
                    success = True
                    self._remove_outbox_event(event_id)
                    logger.info("outbox_delivered_flush", event_id=event_id, attempts=attempt)
                    break
                except Exception as ex:
                    logger.warn("flush_attempt_failed", event_id=event_id, attempt=attempt, error=str(ex))
                    time.sleep(backoff_factor * (2 ** (attempt - 1)))

            results.append((event_id, success))
        self._persist_state()
        return results


# simple helper to compute expected ranks used by tests and fixtures
def compute_rankings_payload(students_payload: List[dict], mode: str = "competition") -> List[dict]:
    svc = RankingService(ranking_mode=mode)
    students = [Student(s["name"], float(s["score"])) for s in students_payload]
    ranked = svc._compute_rankings(students)
    return [asdict(s) for s in ranked]


if __name__ == "__main__":
    # quick demo run
    demo_students = [
        {"name": "Alice", "score": 95},
        {"name": "Bob", "score": 95},
        {"name": "Charlie", "score": 90},
    ]
    svc = RankingService(ranking_mode="competition")
    # inject a naive notifier that prints
    def printer(event, timeout):
        print("Notifier received:", event["event_id"])  # noqa: T201

    svc.notifier = NotifierClient(printer)
    out = svc.process_request(demo_students, idempotency_key="demo-1")
    print(json.dumps(out, indent=2, ensure_ascii=False))
