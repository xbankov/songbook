"""Limit failed sign-in attempts per client IP.

The instance has a single shared password, so without a limit it can be
guessed by trying many passwords quickly. The limiter keeps state in process
memory: the backend runs as one uvicorn process, and a restart only resets the
counters. Accounts are not locked, because there is only one account and
locking it would let anyone keep the owner out.
"""

import math
import time
from collections import deque
from collections.abc import Callable


class LoginRateLimiter:
    """Block a client for the rest of the window after too many failures.

    A client may fail ``max_failures`` times within ``window_seconds``. The
    next attempt is refused until the oldest of those failures is older than
    the window. Refused attempts do not extend the block, so a client can
    always try again after at most one window.
    """

    def __init__(
        self,
        max_failures: int = 5,
        window_seconds: float = 60.0,
        max_tracked_clients: int = 10_000,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if max_failures < 1 or window_seconds <= 0 or max_tracked_clients < 1:
            msg = "Login limiter settings must be positive"
            raise ValueError(msg)
        self._max_failures = max_failures
        self._window = window_seconds
        self._max_clients = max_tracked_clients
        self._clock = clock
        self._failures: dict[str, deque[float]] = {}

    def retry_after(self, client: str) -> int | None:
        """Return the whole seconds the client must wait, or None if allowed."""
        now = self._clock()
        failures = self._recent_failures(client, now)
        if failures is None or len(failures) < self._max_failures:
            return None
        return max(1, math.ceil(failures[0] + self._window - now))

    def record_failure(self, client: str) -> None:
        now = self._clock()
        failures = self._recent_failures(client, now)
        if failures is None:
            self._make_room(now)
            failures = self._failures[client] = deque()
        failures.append(now)
        # Only the newest failures decide whether the client is blocked.
        while len(failures) > self._max_failures:
            failures.popleft()

    def reset(self, client: str) -> None:
        self._failures.pop(client, None)

    def _recent_failures(self, client: str, now: float) -> deque[float] | None:
        failures = self._failures.get(client)
        if failures is None:
            return None
        while failures and failures[0] <= now - self._window:
            failures.popleft()
        if not failures:
            del self._failures[client]
            return None
        return failures

    def _make_room(self, now: float) -> None:
        # Many distinct addresses must not grow memory without bound. Drop
        # expired entries first; if that is not enough, drop the clients that
        # were added first.
        if len(self._failures) < self._max_clients:
            return
        for client in list(self._failures):
            self._recent_failures(client, now)
        while len(self._failures) >= self._max_clients:
            del self._failures[next(iter(self._failures))]
