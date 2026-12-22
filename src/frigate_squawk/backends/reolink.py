"""Reolink backend: the camera's built-in siren over the local Baichuan protocol (port 9000).

Other brands (TP-Link Tapo, ...) plug in the same way: a sibling module implementing
"CameraBackend", plus one line in "backends/__init__.py".
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
from collections.abc import Callable, Mapping
from typing import TYPE_CHECKING, Any, ClassVar

from pydantic import BaseModel, ConfigDict, Field
from reolink_aio.api import Host
from reolink_aio.exceptions import ReolinkError

from frigate_squawk.backends.base import AlertEvent, BackendError, Capability

if TYPE_CHECKING:
    from frigate_squawk.config import CameraConfig

log = logging.getLogger(__name__)

BC_PORT = 9000
HOST_TIMEOUT = 5  # seconds, passed to reolink_aio
CALL_TIMEOUT = 10.0  # seconds, hard bound on each camera call
LOGOUT_TIMEOUT = 3.0
SIREN_SECONDS = 1  # one siren play; the cooldown stops repeats


class ReolinkOptions(BaseModel):
    """The "options:" block of a Reolink camera."""

    # Unknown keys are rejected so a typo, or a plaintext "password:", fails loudly.
    model_config = ConfigDict(extra="forbid", frozen=True)

    host: str = Field(min_length=1)
    channel: int = Field(default=0, ge=0)
    username: str = Field(min_length=1)
    password_env: str = Field(min_length=1, description="Name of the env var with the password")

    def password(self) -> str:
        value = os.environ.get(self.password_env)
        if not value:
            raise BackendError(f"environment variable {self.password_env} is not set")
        return value


class ReolinkBackend:
    capabilities: ClassVar[frozenset[Capability]] = frozenset({Capability.SIREN})

    def __init__(self, host_factory: Callable[..., Any] = Host) -> None:
        self._host_factory = host_factory

    @classmethod
    def validate_options(cls, options: Mapping[str, Any]) -> None:
        ReolinkOptions.model_validate(options)

    @classmethod
    def secret_envs(cls, options: Mapping[str, Any]) -> list[str]:
        return [ReolinkOptions.model_validate(options).password_env]

    async def alert(self, camera: CameraConfig, event: AlertEvent) -> None:
        if camera.capability not in self.capabilities:
            raise BackendError(f"reolink cannot do {camera.capability.value}")
        opts = ReolinkOptions.model_validate(camera.options)
        host = self._host_factory(
            opts.host,
            opts.username,
            opts.password(),
            bc_port=BC_PORT,
            bc_only=True,
            timeout=HOST_TIMEOUT,
        )
        try:
            await asyncio.wait_for(host.get_host_data(), CALL_TIMEOUT)
            if not host.supported(opts.channel, "siren_play"):
                raise BackendError(f"{opts.host} channel {opts.channel} has no siren")
            await asyncio.wait_for(
                host.set_siren(opts.channel, enable=True, duration=SIREN_SECONDS), CALL_TIMEOUT
            )
        except (ReolinkError, TimeoutError, OSError) as exc:
            raise BackendError(f"reolink {opts.host}: {type(exc).__name__}: {exc}") from exc
        finally:
            with contextlib.suppress(Exception):
                await asyncio.wait_for(host.logout(), LOGOUT_TIMEOUT)

    async def close(self) -> None:
        return None  # a Host is created and logged out per alert, nothing is kept open
