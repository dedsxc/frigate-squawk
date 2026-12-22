from __future__ import annotations

from frigate_squawk.cooldown import Cooldown


class FakeClock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def test_blocks_within_window_then_allows() -> None:
    clock = FakeClock()
    cd = Cooldown(60, clock)
    assert cd.try_acquire("front")
    clock.now += 59.9
    assert not cd.try_acquire("front")
    clock.now += 0.2
    assert cd.try_acquire("front")


def test_blocked_attempt_does_not_extend_window() -> None:
    clock = FakeClock()
    cd = Cooldown(60, clock)
    assert cd.try_acquire("front")
    clock.now += 50
    assert not cd.try_acquire("front")
    clock.now += 11  # 61s after the first acquire
    assert cd.try_acquire("front")


def test_cameras_are_independent() -> None:
    cd = Cooldown(60, FakeClock())
    assert cd.try_acquire("front")
    assert cd.try_acquire("back")
    assert not cd.try_acquire("front")


def test_zero_seconds_never_blocks() -> None:
    cd = Cooldown(0, FakeClock())
    assert cd.try_acquire("front")
    assert cd.try_acquire("front")


def test_release_restarts_the_window() -> None:
    cd = Cooldown(60, FakeClock())
    assert cd.try_acquire("front")
    cd.release("front", cd.stamp("front"))
    assert cd.try_acquire("front")


def test_release_leaves_a_newer_cooldown_alone() -> None:
    clock = FakeClock()
    cd = Cooldown(60, clock)
    assert cd.try_acquire("front")
    old = cd.stamp("front")
    clock.now += 61
    assert cd.try_acquire("front")  # a newer window replaced the old stamp
    cd.release("front", old)
    assert not cd.try_acquire("front")
