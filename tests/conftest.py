from __future__ import annotations

import asyncio
from collections.abc import Mapping
from typing import Any, ClassVar

import pytest

from frigate_squawk.backends import AlertEvent, BackendError, CameraBackend
from frigate_squawk.backends.base import Capability
from frigate_squawk.config import AppConfig, CameraConfig
from frigate_squawk.cooldown import Cooldown
from frigate_squawk.service import SquawkService

REOLINK_OPTIONS: dict[str, Any] = {
    "host": "192.0.2.10",
    "channel": 0,
    "username": "admin",
    "password_env": "CAM_PW",
}


class FakeBackend:
    capabilities: ClassVar[frozenset[Capability]] = frozenset({Capability.SIREN})

    def __init__(self, fail: BaseException | None = None) -> None:
        self.fail = fail
        self.alerts: list[tuple[CameraConfig, AlertEvent]] = []
        self.closed = False
        self.gate: asyncio.Event | None = None  # set it to hold alerts until released

    @classmethod
    def validate_options(cls, options: Mapping[str, Any]) -> None:
        return None

    @classmethod
    def secret_envs(cls, options: Mapping[str, Any]) -> list[str]:
        return []

    async def alert(self, camera: CameraConfig, event: AlertEvent) -> None:
        self.alerts.append((camera, event))
        if self.gate is not None:
            await self.gate.wait()
        if self.fail is not None:
            raise self.fail

    async def close(self) -> None:
        self.closed = True


class Clock:
    now = 0.0

    def __call__(self) -> float:
        return self.now


def make(config: AppConfig, backend: FakeBackend) -> tuple[SquawkService, Clock]:
    clock = Clock()

    def factory(type_: str) -> CameraBackend:
        return backend

    return SquawkService(config, Cooldown(config.cooldown_seconds, clock), factory), clock


@pytest.fixture
def backend() -> FakeBackend:
    return FakeBackend()


@pytest.fixture
def camera() -> CameraConfig:
    return CameraConfig(type="reolink", options=dict(REOLINK_OPTIONS))


@pytest.fixture
def config(camera: CameraConfig) -> AppConfig:
    return AppConfig(cameras={"front": camera}, dry_run=False, cooldown_seconds=60)


def review(
    camera: str = "front",
    *,
    type_: str = "new",
    severity: str = "alert",
    before_severity: str | None = None,
    objects: list[str] | None = None,
    zones: list[str] | None = None,
    review_id: str = "1700000000.1-abc",
) -> dict[str, Any]:
    return {
        "type": type_,
        "before": {} if before_severity is None else {"severity": before_severity},
        "after": {
            "id": review_id,
            "camera": camera,
            "severity": severity,
            "data": {
                "objects": ["person"] if objects is None else objects,
                "zones": ["yard"] if zones is None else zones,
            },
        },
    }


__all__ = ["BackendError", "FakeBackend", "make", "review"]
