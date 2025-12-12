import time
from typing import Dict


class SimpleCircuitBreaker:
    def __init__(self, fail_threshold: int = 3, recovery_time_seconds: int = 5):
        self.fail_threshold = fail_threshold
        self.recovery_time_seconds = recovery_time_seconds
        self.failure_count = 0
        self.open_since = None

    def record_failure(self):
        self.failure_count += 1
        if self.failure_count >= self.fail_threshold:
            self.open_since = time.time()

    def record_success(self):
        self.failure_count = 0
        self.open_since = None

    def is_open(self) -> bool:
        if self.open_since is None:
            return False
        if time.time() - self.open_since > self.recovery_time_seconds:
            # after recovery time, reset
            self.failure_count = 0
            self.open_since = None
            return False
        return True


breaker = SimpleCircuitBreaker()
