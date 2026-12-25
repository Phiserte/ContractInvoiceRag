"""Circuit breaker and retry rules for model calls.

After several failures in a row the circuit opens and calls fail at once, so a provider outage or
a rate limit is not hammered. After the cooldown one call is let through to test it.
"""
import threading
import time

from contract_checker.observability import event

TRANSIENT = ("RemoteProtocolError", "ConnectError", "ReadTimeout", "ReadError", "ConnectionError",
             "TimeoutError", "ServiceUnavailable", "ServerError", "InternalServerError", "RateLimitError")


class CircuitOpen(RuntimeError):
    pass


def is_transient(error: Exception) -> bool:
    """Worth retrying: the network or the provider, not a mistake in the request."""
    return any(part in type(error).__name__ for part in TRANSIENT)


class Breaker:
    def __init__(self, threshold: int = 5, cooldown: float = 60, clock=time.monotonic):
        self.threshold, self.cooldown, self.clock = threshold, cooldown, clock
        self.failures, self.opened_at = 0, None
        self.lock = threading.Lock()

    def call(self, action):
        with self.lock:
            if self.opened_at is not None:
                wait = self.cooldown - (self.clock() - self.opened_at)
                if wait > 0:
                    raise CircuitOpen(f"model calls paused after {self.failures} failures; try in {wait:.0f} s")
                self.opened_at = self.clock()  # this caller is the test; others keep waiting
        try:
            result = action()
        except Exception as e:
            if is_transient(e):  # a bad request says nothing about the provider's health
                with self.lock:
                    self.failures += 1
                    if self.failures >= self.threshold:
                        self.opened_at = self.clock()
                        event("breaker.open", failures=self.failures)
            raise
        with self.lock:
            self.failures, self.opened_at = 0, None
        return result


MODEL_BREAKER = Breaker()
