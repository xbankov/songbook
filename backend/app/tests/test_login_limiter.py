import pytest

from app.services.login_limiter import LoginRateLimiter


class FakeClock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock()


def test_allows_attempts_below_the_limit(clock: FakeClock):
    limiter = LoginRateLimiter(max_failures=5, window_seconds=60, clock=clock)
    for _ in range(4):
        limiter.record_failure("1.2.3.4")
    assert limiter.retry_after("1.2.3.4") is None


def test_blocks_after_the_limit_until_the_oldest_failure_expires(clock: FakeClock):
    limiter = LoginRateLimiter(max_failures=5, window_seconds=60, clock=clock)
    limiter.record_failure("1.2.3.4")
    clock.now += 10
    for _ in range(4):
        limiter.record_failure("1.2.3.4")

    assert limiter.retry_after("1.2.3.4") == 50
    clock.now += 49.5
    assert limiter.retry_after("1.2.3.4") == 1
    clock.now += 0.5
    assert limiter.retry_after("1.2.3.4") is None


def test_failures_outside_the_window_do_not_count(clock: FakeClock):
    limiter = LoginRateLimiter(max_failures=2, window_seconds=60, clock=clock)
    limiter.record_failure("1.2.3.4")
    clock.now += 61
    limiter.record_failure("1.2.3.4")
    assert limiter.retry_after("1.2.3.4") is None


def test_clients_are_counted_separately(clock: FakeClock):
    limiter = LoginRateLimiter(max_failures=1, window_seconds=60, clock=clock)
    limiter.record_failure("1.2.3.4")
    assert limiter.retry_after("1.2.3.4") == 60
    assert limiter.retry_after("5.6.7.8") is None


def test_reset_clears_the_client(clock: FakeClock):
    limiter = LoginRateLimiter(max_failures=1, window_seconds=60, clock=clock)
    limiter.record_failure("1.2.3.4")
    limiter.reset("1.2.3.4")
    assert limiter.retry_after("1.2.3.4") is None
    limiter.reset("never-seen")


def test_tracked_clients_are_capped(clock: FakeClock):
    limiter = LoginRateLimiter(
        max_failures=1, window_seconds=60, max_tracked_clients=2, clock=clock
    )
    limiter.record_failure("a")
    limiter.record_failure("b")
    limiter.record_failure("c")
    # The client added first is dropped to make room.
    assert limiter.retry_after("a") is None
    assert limiter.retry_after("b") == 60
    assert limiter.retry_after("c") == 60


def test_expired_clients_are_dropped_before_live_ones(clock: FakeClock):
    limiter = LoginRateLimiter(
        max_failures=1, window_seconds=60, max_tracked_clients=2, clock=clock
    )
    limiter.record_failure("old")
    clock.now += 30
    limiter.record_failure("live")
    clock.now += 31
    limiter.record_failure("new")
    assert limiter.retry_after("live") == 29
    assert limiter.retry_after("new") == 60


@pytest.mark.parametrize(
    "kwargs",
    [{"max_failures": 0}, {"window_seconds": 0}, {"max_tracked_clients": 0}],
)
def test_rejects_invalid_settings(kwargs: dict):
    with pytest.raises(ValueError, match="must be positive"):
        LoginRateLimiter(**kwargs)
