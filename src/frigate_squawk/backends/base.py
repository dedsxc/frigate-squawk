"""The camera backend contract.

A backend knows how to make ONE brand of camera make noise. To add a brand (TP-Link Tapo,
...), drop a new module next to this file that implements "CameraBackend", then add one
line to "BACKENDS" in "backends/__init__.py".

Config shape: every camera has a common base (type, capability, zones, labels) and an
"options" mapping that only the backend class understands. The backend validates it at
config load time through "validate_options", so a bad config fails at startup.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING, Any, ClassVar, Protocol

if TYPE_CHECKING:
    from frigate_squawk.config import CameraConfig


class Capability(StrEnum):
    SIREN = "siren"
    AUDIO_FILE = "audio_file"  # reserved: play an uploaded sound
    TTS = "tts"  # reserved: speak a text


class BackendError(Exception):
    """The camera could not play the alert (unreachable, unsupported, bad credentials)."""


@dataclass(frozen=True, slots=True)
class AlertEvent:
    """What happened, handed to the backend. Small on purpose: audio can extend it later."""

    camera: str  # the Frigate camera name
    review_id: str  # truncated to 64 chars, still untrusted text
    labels: tuple[str, ...] = ()
    zones: tuple[str, ...] = ()


class CameraBackend(Protocol):
    capabilities: ClassVar[frozenset[Capability]]

    @classmethod
    def validate_options(cls, options: Mapping[str, Any]) -> None:
        """Raise pydantic.ValidationError (or ValueError) if "options" is not valid.

        Messages must never contain the offending input values (it may be a password).
        """
        ...

    @classmethod
    def secret_envs(cls, options: Mapping[str, Any]) -> list[str]:
        """Names of the env vars that hold this camera's secrets (options already valid)."""
        ...

    async def alert(self, camera: CameraConfig, event: AlertEvent) -> None:
        """Perform "camera.capability" on the camera. Raise "BackendError" on failure."""
        ...

    async def close(self) -> None:
        """Release any long-lived resources."""
        ...
