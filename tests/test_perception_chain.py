"""Field -> camera -> HSV detector -> world coordinates, checked against ground truth."""

from __future__ import annotations

import math
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "host"))

from spoton.camera import Camera, Pose
from spoton.config import load_config
from spoton.detector_hsv import HsvDetector
from spoton.field import Field, ensure_field, load_field


@pytest.fixture(scope="module")
def small_field() -> tuple[dict, Field]:
    cfg = load_config()
    # a short field keeps the test fast; same generator and palette as the demo field
    cfg["field"]["n_range_m"] = [20.0, 32.0]
    cfg["field"]["weed_density_per_100m2"] = 40
    ensure_field(cfg, "_test_small", seed=7)
    return cfg, load_field("_test_small")


@pytest.mark.parametrize("yaw_deg", [0.0, 180.0, 90.0, 33.0])
def test_detections_match_truth(small_field: tuple[dict, Field], yaw_deg: float) -> None:
    cfg, field = small_field
    cam = Camera(cfg, field)
    cam.motion_blur = False
    det = HsvDetector(cfg)
    yaw = math.radians(yaw_deg)
    weeds = field.truth["weeds"]
    assert len(weeds) >= 10
    checked = 0
    for w in weeds:
        # put the weed near the image centre: vehicle is ahead_m behind it along the heading
        pose = Pose(w["n"] - math.cos(yaw) * cam.ahead_m, w["e"] - math.sin(yaw) * cam.ahead_m, yaw)
        found = [(cam.pixel_to_world(d.x, d.y, pose), d) for d in det.detect(cam.render(pose))]
        assert found, f"weed {w['id']} not detected at yaw {yaw_deg}"
        (n, e), d = min(found, key=lambda f: math.hypot(f[0][0] - w["n"], f[0][1] - w["e"]))
        assert math.hypot(n - w["n"], e - w["e"]) < 0.02, f"weed {w['id']}"
        radius = d.radius_px * cam.m_per_px_across
        assert abs(radius - w["r"]) < max(0.015, 0.2 * w["r"]), f"weed {w['id']} radius"
        assert d.conf >= cfg["detector"]["conf_min"]
        checked += 1
    assert checked == len(weeds)


def test_crops_are_not_detected(small_field: tuple[dict, Field]) -> None:
    cfg, field = small_field
    cam = Camera(cfg, field)
    det = HsvDetector(cfg)
    weeds = field.truth["weeds"]
    false_hits = 0
    for n in (22.0, 25.0, 28.0):
        pose = Pose(n - cam.ahead_m, 0.0, 0.0)
        for d in det.detect(cam.render(pose)):
            wn, we = cam.pixel_to_world(d.x, d.y, pose)
            if min(math.hypot(wn - w["n"], we - w["e"]) for w in weeds) > 0.20:
                false_hits += 1
    assert false_hits == 0


def test_footprint_geometry(small_field: tuple[dict, Field]) -> None:
    cfg, field = small_field
    cam = Camera(cfg, field)
    # heading east: image centre is ahead_m east of the vehicle; image right is south
    pose = Pose(25.0, 0.0, math.pi / 2)
    n, e = cam.pixel_to_world(cam.width / 2, cam.height / 2, pose)
    assert n == pytest.approx(25.0) and e == pytest.approx(cam.ahead_m)
    n, e = cam.pixel_to_world(cam.width, cam.height / 2, pose)
    assert n == pytest.approx(25.0 - cam.across_m / 2) and e == pytest.approx(cam.ahead_m)
    assert cam.first_seen_ahead_m() == pytest.approx(5.1)
