"""Event handler: filter -> cooldown -> backend (or just a log line in dry-run).

The backend call runs in a background task so the caller (webhook, MQTT loop) never waits
for a slow camera. The cooldown starts when the alert is accepted and is given back if the
alert fails, so a camera that was unreachable can be retried by the next event.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable, Mapping
from enum import StrEnum
from typing import Any

from frigate_squawk.backends import AlertEvent, CameraBackend, create_backend
from frigate_squawk.config import AppConfig, CameraConfig
from frigate_squawk.cooldown import Cooldown
from frigate_squawk.filters import evaluate

log = logging.getLogger(__name__)


class Outcome(StrEnum):
    IGNORED = "ignored"
    COOLDOWN = "cooldown"
    DRY_RUN = "dry_run"
    ACCEPTED = "accepted"  # the alert runs in the background; its result is only logged
    FAILED = "failed"  # internal error while handling the event


class SquawkService:
    def __init__(
        self,
        config: AppConfig,
        cooldown: Cooldown | None = None,
        backend_factory: Callable[[str], CameraBackend] = create_backend,
    ) -> None:
        self._config = config
        self._cooldown = cooldown or Cooldown(config.cooldown_seconds)
        self._backend_factory = backend_factory
        self._backends: dict[str, CameraBackend] = {}
        self._locks: dict[str, asyncio.Lock] = {}
        self._tasks: set[asyncio.Task[None]] = set()

    def _backend(self, type_: str) -> CameraBackend:
        if type_ not in self._backends:
            self._backends[type_] = self._backend_factory(type_)
        return self._backends[type_]

    async def handle_event(self, payload: Mapping[str, Any]) -> Outcome:
        """Decide what to do with one Frigate review. Never raises, never waits for a camera."""
        try:
            return self._dispatch(payload)
        except Exception:
            log.warning("could not handle event", exc_info=True)
            return Outcome.FAILED

    def _dispatch(self, payload: Mapping[str, Any]) -> Outcome:
        decision = evaluate(payload, self._config.cameras)
        if decision.event is None:
            log.debug("ignored: %s", decision.reason)
            return Outcome.IGNORED
        event = decision.event
        camera = self._config.cameras[event.camera]

        # Check-and-set is synchronous (no await in between), so concurrent events cannot race.
        if not self._cooldown.try_acquire(event.camera):
            log.info("cooldown: skip camera=%s review=%r", event.camera, event.review_id)
            return Outcome.COOLDOWN

        if self._config.dry_run:
            log.info(
                "DRY-RUN would alert camera=%s type=%s capability=%s review=%r labels=%r zones=%r",
                event.camera,
                camera.type,
                camera.capability.value,
                event.review_id,
                list(event.labels),
                list(event.zones),
            )
            return Outcome.DRY_RUN

        stamp = self._cooldown.stamp(event.camera)
        try:
            task = asyncio.create_task(self._run_alert(camera, event, stamp))
        except BaseException:
            self._cooldown.release(event.camera, stamp)
            raise
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return Outcome.ACCEPTED

    async def _run_alert(
        self, camera: CameraConfig, event: AlertEvent, stamp: float | None
    ) -> None:
        lock = self._locks.setdefault(event.camera, asyncio.Lock())
        succeeded = False
        try:
            async with lock:
                await self._backend(camera.type).alert(camera, event)
            succeeded = True
            log.info(
                "alerted camera=%s type=%s review=%r", event.camera, camera.type, event.review_id
            )
        except Exception:
            # Anything: a backend bug, a bad option, a library error. Never kill the task loop.
            log.warning(
                "alert failed camera=%s review=%r", event.camera, event.review_id, exc_info=True
            )
        finally:
            if not succeeded:  # failure or cancellation: give the cooldown back
                self._cooldown.release(event.camera, stamp)

    async def drain(self) -> None:
        """Wait for the alerts that are in flight (tests and shutdown)."""
        while self._tasks:
            await asyncio.gather(*list(self._tasks), return_exceptions=True)

    async def close(self) -> None:
        for task in list(self._tasks):
            task.cancel()
        await self.drain()
        for backend in self._backends.values():
            try:
                await backend.close()
            except Exception:
                log.warning("backend close failed", exc_info=True)
        self._backends.clear()
