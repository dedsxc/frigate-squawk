"""Pure decision: does this Frigate review payload trigger an alert?"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from frigate_squawk.backends.base import AlertEvent
from frigate_squawk.config import CameraConfig

MAX_REVIEW_ID = 64


@dataclass(frozen=True, slots=True)
class Decision:
    event: AlertEvent | None
    reason: str

    @property
    def trigger(self) -> bool:
        return self.event is not None


def _strings(value: Any) -> tuple[str, ...]:
    if not isinstance(value, list):
        return ()
    return tuple(v for v in value if isinstance(v, str))


def _short(value: Any) -> str:
    """Bounded repr of untrusted input, safe to put in a log line."""
    return repr(str(value)[:MAX_REVIEW_ID])


def evaluate(payload: Mapping[str, Any], cameras: Mapping[str, CameraConfig]) -> Decision:
    """Accept reviews of severity "alert" on a configured camera, when they are:

    - type "new", or
    - type "update" that escalates: before.severity is a string other than "alert" and
      after.severity is "alert" (an update that was already an alert is ignored).

    If the camera lists "zones" or "labels", at least one of the review's zones (resp.
    labels) must be in that list.
    """
    kind = payload.get("type")
    after = payload.get("after")
    if kind not in ("new", "update"):
        return Decision(None, f"type {_short(kind)} is not 'new' or 'update'")
    if not isinstance(after, Mapping):
        return Decision(None, "no 'after' object")
    if after.get("severity") != "alert":
        return Decision(None, f"severity {_short(after.get('severity'))} is not 'alert'")
    if kind == "update":
        before = payload.get("before")
        before_severity = before.get("severity") if isinstance(before, Mapping) else None
        if not isinstance(before_severity, str) or before_severity == "alert":
            return Decision(None, "update is not an escalation to 'alert'")

    name = after.get("camera")
    if not isinstance(name, str) or name not in cameras:
        return Decision(None, f"camera {_short(name)} is not configured")
    camera = cameras[name]

    data = after.get("data")
    data = data if isinstance(data, Mapping) else {}
    labels = _strings(data.get("objects"))
    zones = _strings(data.get("zones"))

    if camera.zones and not set(zones) & set(camera.zones):
        return Decision(None, f"zones {list(zones)} not in {camera.zones}")
    if camera.labels and not set(labels) & set(camera.labels):
        return Decision(None, f"labels {list(labels)} not in {camera.labels}")

    review_id = str(after.get("id", ""))[:MAX_REVIEW_ID]
    return Decision(AlertEvent(name, review_id, labels, zones), "match")
