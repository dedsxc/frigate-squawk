"""Backend registry: maps the camera "type" string from the config to a backend class."""

from __future__ import annotations

from frigate_squawk.backends.base import AlertEvent, BackendError, CameraBackend, Capability
from frigate_squawk.backends.reolink import ReolinkBackend

# One line per supported brand. Tapo and others plug in here.
BACKENDS: dict[str, type[CameraBackend]] = {
    "reolink": ReolinkBackend,
}


def create_backend(type_: str) -> CameraBackend:
    try:
        factory = BACKENDS[type_]
    except KeyError:
        known = ", ".join(sorted(BACKENDS))
        raise BackendError(f"unknown camera type {type_[:64]!r} (known: {known})") from None
    return factory()


__all__ = [
    "BACKENDS",
    "AlertEvent",
    "BackendError",
    "CameraBackend",
    "Capability",
    "create_backend",
]
