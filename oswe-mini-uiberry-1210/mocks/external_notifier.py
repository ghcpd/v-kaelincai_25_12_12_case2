"""Mock external notifier with configurable behaviors for tests.

Provides three behaviors:
- immediate: succeed immediately
- flaky: fail N times then succeed
- delayed: sleep longer than timeout to simulate timeout
"""
import time


class MockNotifier:
    def __init__(self, mode: str = "immediate", fail_times: int = 0, delay: float = 0.0):
        self.mode = mode
        self.fail_times = fail_times
        self._calls = 0
        self.delay = delay

    def send(self, event: dict, timeout: float = 1.0):
        self._calls += 1
        # simulate delay
        if self.delay > 0:
            # If delay exceeds timeout we simulate a timeout by sleeping
            time.sleep(self.delay)

        if self.mode == "immediate":
            return True

        if self.mode == "flaky":
            if self._calls <= self.fail_times:
                raise RuntimeError(f"transient_failure_{self._calls}")
            return True

        if self.mode == "delayed":
            # simulate service that's too slow
            raise RuntimeError("timeout")

        raise RuntimeError("unknown_mode")


def build_notifier(mode: str = "immediate", fail_times: int = 0, delay: float = 0.0):
    m = MockNotifier(mode=mode, fail_times=fail_times, delay=delay)
    # return a callable compatible with NotifierClient.send
    return m.send
