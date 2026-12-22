from __future__ import annotations

from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from reolink_aio.exceptions import ReolinkError

from frigate_squawk.backends import BACKENDS, AlertEvent, BackendError, create_backend
from frigate_squawk.backends.reolink import ReolinkBackend
from frigate_squawk.config import CameraConfig

EVENT = AlertEvent("front", "rev-1", ("person",), ("yard",))


@pytest.fixture(autouse=True)
def password(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CAM_PW", "not-a-real-secret")


def fake_host(*, supported: bool = True) -> MagicMock:
    host = MagicMock()
    host.get_host_data = AsyncMock()
    host.set_siren = AsyncMock()
    host.logout = AsyncMock()
    host.supported = MagicMock(return_value=supported)
    return host


def backend_with(host: MagicMock) -> tuple[ReolinkBackend, MagicMock]:
    factory = MagicMock(return_value=host)
    return ReolinkBackend(host_factory=factory), factory


async def test_alert_plays_siren_once_and_logs_out(camera: CameraConfig) -> None:
    host = fake_host()
    backend, factory = backend_with(host)
    await backend.alert(camera, EVENT)
    factory.assert_called_once_with(
        "192.0.2.10", "admin", "not-a-real-secret", bc_port=9000, bc_only=True, timeout=5
    )
    host.get_host_data.assert_awaited_once()
    host.supported.assert_called_once_with(0, "siren_play")
    host.set_siren.assert_awaited_once_with(0, enable=True, duration=1)
    host.logout.assert_awaited_once()


async def test_unsupported_siren_raises_and_logs_out(camera: CameraConfig) -> None:
    host = fake_host(supported=False)
    backend, _ = backend_with(host)
    with pytest.raises(BackendError, match="no siren"):
        await backend.alert(camera, EVENT)
    host.set_siren.assert_not_awaited()
    host.logout.assert_awaited_once()


async def test_camera_error_becomes_backend_error(camera: CameraConfig) -> None:
    host = fake_host()
    host.set_siren.side_effect = ReolinkError("login failed")
    backend, _ = backend_with(host)
    with pytest.raises(BackendError, match="login failed"):
        await backend.alert(camera, EVENT)
    host.logout.assert_awaited_once()


async def test_missing_password_env_is_a_backend_error(
    camera: CameraConfig, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("CAM_PW")
    host = fake_host()
    backend, factory = backend_with(host)
    with pytest.raises(BackendError, match="CAM_PW"):
        await backend.alert(camera, EVENT)
    factory.assert_not_called()


async def test_logout_failure_is_swallowed(camera: CameraConfig) -> None:
    host = fake_host()
    host.logout.side_effect = RuntimeError("socket closed")
    backend, _ = backend_with(host)
    await backend.alert(camera, EVENT)


async def test_timeout_is_bounded(camera: CameraConfig, monkeypatch: pytest.MonkeyPatch) -> None:
    import asyncio

    from frigate_squawk.backends import reolink

    monkeypatch.setattr(reolink, "CALL_TIMEOUT", 0.01)
    host = fake_host()

    async def hang(*_: Any, **__: Any) -> None:
        await asyncio.sleep(5)

    host.get_host_data.side_effect = hang
    backend, _ = backend_with(host)
    with pytest.raises(BackendError):
        await backend.alert(camera, EVENT)
    host.logout.assert_awaited_once()


def test_registry_and_capabilities() -> None:
    assert isinstance(create_backend("reolink"), ReolinkBackend)
    assert set(BACKENDS) == {"reolink"}
    assert {c.value for c in BACKENDS["reolink"].capabilities} == {"siren"}
    with pytest.raises(BackendError, match="unknown camera type 'tapo'"):
        create_backend("tapo")


def test_options_are_validated_by_the_backend_class() -> None:
    from pydantic import ValidationError

    ReolinkBackend.validate_options({"host": "h", "username": "u", "password_env": "P"})
    with pytest.raises(ValidationError):
        ReolinkBackend.validate_options({"host": "h"})
