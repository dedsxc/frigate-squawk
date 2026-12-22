from __future__ import annotations

import asyncio
import logging

import pytest

from frigate_squawk.backends import BackendError
from frigate_squawk.config import AppConfig
from frigate_squawk.service import Outcome, SquawkService
from tests.conftest import FakeBackend, make, review


async def ring(service: SquawkService, payload: dict[str, object] | None = None) -> Outcome:
    outcome = await service.handle_event(payload or review())
    await service.drain()
    return outcome


async def test_alert_calls_backend_with_event(config: AppConfig) -> None:
    backend = FakeBackend()
    service, _ = make(config, backend)
    assert await ring(service) is Outcome.ACCEPTED
    assert len(backend.alerts) == 1
    camera, event = backend.alerts[0]
    assert camera.options["host"] == "192.0.2.10"
    assert (event.camera, event.review_id) == ("front", "1700000000.1-abc")
    assert event.labels == ("person",)
    assert event.zones == ("yard",)


async def test_handle_event_returns_before_the_camera_answers(config: AppConfig) -> None:
    backend = FakeBackend()
    backend.gate = asyncio.Event()
    service, _ = make(config, backend)
    assert await service.handle_event(review()) is Outcome.ACCEPTED  # did not wait for the gate
    backend.gate.set()
    await service.drain()
    assert len(backend.alerts) == 1


async def test_cooldown_blocks_second_event_until_expiry(config: AppConfig) -> None:
    backend = FakeBackend()
    service, clock = make(config, backend)
    assert await ring(service) is Outcome.ACCEPTED
    assert await ring(service) is Outcome.COOLDOWN
    clock.now += 61
    assert await ring(service) is Outcome.ACCEPTED
    assert len(backend.alerts) == 2


async def test_failed_alert_does_not_consume_the_cooldown(
    config: AppConfig, caplog: pytest.LogCaptureFixture
) -> None:
    backend = FakeBackend(fail=BackendError("boom"))
    service, _ = make(config, backend)
    with caplog.at_level(logging.WARNING):
        assert await ring(service) is Outcome.ACCEPTED
    assert "alert failed camera=front" in caplog.text
    backend.fail = None
    assert await ring(service) is Outcome.ACCEPTED  # not COOLDOWN: the failure gave it back
    assert len(backend.alerts) == 2
    assert await ring(service) is Outcome.COOLDOWN  # the success did start it


async def test_unexpected_backend_exception_is_contained(
    config: AppConfig, caplog: pytest.LogCaptureFixture
) -> None:
    service, _ = make(config, FakeBackend(fail=RuntimeError("library bug")))
    with caplog.at_level(logging.WARNING):
        assert await ring(service) is Outcome.ACCEPTED
    record = next(r for r in caplog.records if "alert failed" in r.getMessage())
    assert record.exc_info is not None
    assert record.levelno == logging.WARNING


async def test_internal_error_never_raises(
    config: AppConfig, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    service, _ = make(config, FakeBackend())

    def explode(*_: object) -> None:
        raise ValueError("config went bad")

    monkeypatch.setattr("frigate_squawk.service.evaluate", explode)
    with caplog.at_level(logging.WARNING):
        assert await service.handle_event(review()) is Outcome.FAILED
    assert "could not handle event" in caplog.text


async def test_same_camera_alerts_never_overlap(config: AppConfig) -> None:
    backend = FakeBackend()
    backend.gate = asyncio.Event()
    service, clock = make(config.model_copy(update={"cooldown_seconds": 1}), backend)
    assert await service.handle_event(review()) is Outcome.ACCEPTED
    clock.now += 2  # cooldown over, first alert still in flight
    assert await service.handle_event(review()) is Outcome.ACCEPTED
    await asyncio.sleep(0)
    assert len(backend.alerts) == 1  # the second waits on the per-camera lock
    backend.gate.set()
    await service.drain()
    assert len(backend.alerts) == 2


async def test_ignored_events_do_not_start_cooldown(config: AppConfig) -> None:
    backend = FakeBackend()
    service, _ = make(config, backend)
    assert await ring(service, review(type_="end")) is Outcome.IGNORED
    assert await ring(service) is Outcome.ACCEPTED


async def test_dry_run_never_touches_backend(
    config: AppConfig, caplog: pytest.LogCaptureFixture
) -> None:
    backend = FakeBackend()
    service, _ = make(config.model_copy(update={"dry_run": True}), backend)
    with caplog.at_level(logging.INFO):
        assert await ring(service) is Outcome.DRY_RUN
    assert backend.alerts == []
    assert "DRY-RUN would alert camera=front" in caplog.text


async def test_review_id_is_logged_with_repr(
    config: AppConfig, caplog: pytest.LogCaptureFixture
) -> None:
    service, _ = make(config.model_copy(update={"dry_run": True}), FakeBackend())
    with caplog.at_level(logging.INFO):
        await ring(service, review(review_id="a\nFORGED LOG LINE"))
    assert "\nFORGED" not in caplog.text
    assert "review='a\\nFORGED LOG LINE'" in caplog.text


async def test_close_closes_backends(config: AppConfig) -> None:
    backend = FakeBackend()
    service, _ = make(config, backend)
    await ring(service)
    await service.close()
    assert backend.closed
