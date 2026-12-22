"""Per-camera cooldown with an injectable clock."""

from __future__ import annotations

import time
from collections.abc import Callable


class Cooldown:
    def __init__(self, seconds: float, clock: Callable[[], float] = time.monotonic) -> None:
        self._seconds = seconds
        self._clock = clock
        self._last: dict[str, float] = {}

    def try_acquire(self, key: str) -> bool:
        """Return True and start the cooldown for "key", or False if it is still running."""
        now = self._clock()
        last = self._last.get(key)
        if last is not None and now - last < self._seconds:
            return False
        self._last[key] = now
        return True

    def stamp(self, key: str) -> float | None:
        """The time the cooldown for "key" started, to hand back to "release"."""
        return self._last.get(key)

    def release(self, key: str, stamp: float | None) -> None:
        """Undo the "try_acquire" that produced "stamp" (the alert it guarded failed).

        An acquire only succeeds when the previous window is over, so forgetting the key
        restores the state from before it. If a newer acquire replaced the stamp meanwhile,
        that newer cooldown is left alone.
        """
        if stamp is not None and self._last.get(key) == stamp:
            del self._last[key]
