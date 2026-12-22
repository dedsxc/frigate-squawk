from __future__ import annotations

from typing import Any

from frigate_squawk.config import CameraConfig
from frigate_squawk.filters import evaluate
from tests.conftest import review


def cams(camera: CameraConfig, **changes: Any) -> dict[str, CameraConfig]:
    return {"front": camera.model_copy(update=changes)}


def test_matches_new_alert(camera: CameraConfig) -> None:
    decision = evaluate(review(), cams(camera))
    assert decision.trigger
    assert decision.event is not None
    assert decision.event.camera == "front"
    assert decision.event.labels == ("person",)
    assert decision.event.zones == ("yard",)


def test_escalation_update_rings(camera: CameraConfig) -> None:
    payload = review(type_="update", before_severity="detection")
    assert evaluate(payload, cams(camera)).trigger


def test_update_without_escalation_is_ignored(camera: CameraConfig) -> None:
    for before in ("alert", "detection", None):
        severity = "detection" if before == "detection" else "alert"
        payload = review(type_="update", severity=severity, before_severity=before)
        assert not evaluate(payload, cams(camera)).trigger, before
    # no usable "before" at all
    payload = review(type_="update")
    payload["before"] = "garbage"
    assert not evaluate(payload, cams(camera)).trigger


def test_ignores_end(camera: CameraConfig) -> None:
    assert not evaluate(review(type_="end", before_severity="detection"), cams(camera)).trigger


def test_ignores_detection_severity(camera: CameraConfig) -> None:
    assert not evaluate(review(severity="detection"), cams(camera)).trigger


def test_ignores_unknown_camera(camera: CameraConfig) -> None:
    assert not evaluate(review("garage"), cams(camera)).trigger


def test_zone_filter(camera: CameraConfig) -> None:
    allowed = cams(camera, zones=["porch", "yard"])
    assert evaluate(review(zones=["yard"]), allowed).trigger
    assert not evaluate(review(zones=["street"]), allowed).trigger
    assert not evaluate(review(zones=[]), allowed).trigger


def test_label_filter(camera: CameraConfig) -> None:
    allowed = cams(camera, labels=["person"])
    assert evaluate(review(objects=["car", "person"]), allowed).trigger
    assert not evaluate(review(objects=["car"]), allowed).trigger


def test_zone_and_label_both_required(camera: CameraConfig) -> None:
    both = cams(camera, zones=["yard"], labels=["person"])
    assert evaluate(review(), both).trigger
    assert not evaluate(review(objects=["dog"]), both).trigger
    assert not evaluate(review(zones=["street"]), both).trigger


def test_review_id_is_truncated(camera: CameraConfig) -> None:
    decision = evaluate(review(review_id="x" * 500), cams(camera))
    assert decision.event is not None
    assert len(decision.event.review_id) == 64


def test_malformed_payloads_do_not_raise(camera: CameraConfig) -> None:
    for bad in ({}, {"type": "new"}, {"type": "new", "after": "x"}, {"type": "new", "after": {}}):
        assert not evaluate(bad, cams(camera)).trigger
    odd = review()
    odd["after"]["data"] = {"objects": "person", "zones": None}
    assert evaluate(odd, cams(camera)).trigger
