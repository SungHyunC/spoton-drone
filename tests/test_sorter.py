"""The sorter scene (docs/SORTER.md): the configuration overlay, the belt simulator and
its encoder, the ODOMETRY ground truth, and the belt generator."""

from __future__ import annotations

import json
import math
import socket
import time
from pathlib import Path

import numpy as np
import pytest
from pymavlink.dialects.v20 import common as mav
from spoton import belt_field
from spoton.beltsim import NAN_COV, Belt, Encoder
from spoton.config import REPO_ROOT, field_name_for_seed, load_config, scene_name
from spoton.detector_hsv import HsvDetector
from spoton.guestconf import guest_conf, parse_conf
from spoton.mavio import TeeLink

DRONE = REPO_ROOT / "config" / "spoton.yaml"
SORTER = REPO_ROOT / "config" / "sorter.yaml"


@pytest.fixture(autouse=True)
def _no_address_overrides(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("SPOTON_GUEST_IP", raising=False)
    monkeypatch.delenv("SPOTON_HOST_IP", raising=False)


# -- configuration ----------------------------------------------------------------

def test_the_sorter_replaces_whole_sections_and_keeps_the_rest() -> None:
    drone, sorter = load_config(DRONE), load_config(SORTER)
    assert scene_name(drone) == "drone" and scene_name(sorter) == "sorter"
    # a section the scene names replaces the base's whole: no drone profile on the belt
    assert "const5" in drone["mission"]["profiles"]
    assert set(sorter["mission"]["profiles"]) == {
        "const1", "const2", "const3", "step3to1", "step1to3", "ramp1to3", "stop2"}
    assert sorter["boom"]["n_nozzles"] == 8 and drone["boom"]["n_nozzles"] == 4
    # the sections it leaves out are the drone's
    for section in ("network", "px4", "sched"):
        assert sorter[section] == drone[section]


def test_extends_is_relative_to_the_file_and_refuses_a_circle(tmp_path: Path) -> None:
    (tmp_path / "base.yaml").write_text("a: {x: 1, y: 2}\nb: {z: 3}\n", encoding="utf-8")
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "top.yaml").write_text("extends: ../base.yaml\na: {x: 5}\n",
                                               encoding="utf-8")
    assert load_config(tmp_path / "sub" / "top.yaml") == {"a": {"x": 5}, "b": {"z": 3}}

    (tmp_path / "x.yaml").write_text("extends: y.yaml\n", encoding="utf-8")
    (tmp_path / "y.yaml").write_text("extends: x.yaml\n", encoding="utf-8")
    with pytest.raises(ValueError, match="circle"):
        load_config(tmp_path / "x.yaml")


def test_belts_and_fields_have_their_own_names() -> None:
    drone, sorter = load_config(DRONE), load_config(SORTER)
    assert field_name_for_seed(sorter, 1) == "belt_s01"
    assert field_name_for_seed(sorter, 2) == "belt_s02"
    assert field_name_for_seed(drone, 2) == "field_s02"


def test_the_guest_reads_the_scene_from_its_conf_file() -> None:
    conf = parse_conf(guest_conf(load_config(SORTER)))
    assert conf["boom.n_nozzles"] == "8"
    assert conf["planner.v_nom_mps"] == "2.0"
    assert float(conf["camera.visible_ahead_m"]) == pytest.approx(0.4 + 0.375 / 2.0)
    # what the host keeps to itself does not go to the guest
    assert not any(k.startswith(("plant.", "belt.", "scene.")) for k in conf)


# -- the belt -----------------------------------------------------------------------

def run_belt(cfg: dict, profile: str, dt: float = 0.001,
             t_max: float = 120.0) -> tuple[Belt, np.ndarray]:
    belt = Belt(cfg, cfg["mission"]["profiles"][profile])
    belt.running = True
    t, rows = 0.0, []
    while not belt.finished and t < t_max:
        belt.advance(dt)
        t += dt
        rows.append((t, belt.s, belt.v, belt.frac))
    return belt, np.array(rows)


@pytest.mark.parametrize("profile", ["const1", "const3", "step3to1", "ramp1to3"])
def test_the_belt_follows_its_profile_within_the_drive_limits(profile: str) -> None:
    cfg = load_config(SORTER)
    belt, r = run_belt(cfg, profile)
    assert belt.finished and belt.s >= belt.s_end
    accel = np.abs(np.diff(r[:, 2])) / 0.001
    assert accel.max() <= float(cfg["belt"]["accel_mps2"]) + 1e-6
    # the travel is the integral of the speed
    assert np.allclose(np.diff(r[:, 1]), (r[1:, 2] + r[:-1, 2]) / 2.0 * 0.001, atol=1e-6)
    # at speed before the camera can see the first item
    visible = float(cfg["camera"]["ahead_m"]) + float(cfg["camera"]["footprint_m"][0]) / 2.0
    first_seen = r[r[:, 1] + visible >= belt.n0][0]
    p = cfg["mission"]["profiles"][profile]
    assert first_seen[2] == pytest.approx(float(p.get("v", p.get("v1", 0.0))), abs=1e-6)


def test_the_stop_profile_brakes_stands_and_restarts() -> None:
    cfg = load_config(SORTER)
    p = cfg["mission"]["profiles"]["stop2"]
    belt, r = run_belt(cfg, "stop2")
    assert belt.finished
    still = r[(r[:, 2] == 0.0) & (r[:, 1] > belt.n0) & (r[:, 1] < belt.n1)]
    assert len(still) * 0.001 == pytest.approx(float(p["hold_s"]), abs=0.003)
    assert np.ptp(still[:, 1]) == 0.0                  # it stands still where it stopped
    assert still[0, 3] >= float(p["at_frac"])
    after = r[r[:, 0] > still[-1, 0]]
    assert after[:, 2].max() == pytest.approx(float(p["v"]))


def test_the_encoder_counts_and_a_late_read_still_has_a_speed() -> None:
    enc = Encoder(0.0001, 0.01)
    for t_ms in range(50):
        s = 2.0 * t_ms / 1000.0
        pos, v = enc.read(t_ms, s)
        assert -1e-12 <= s - pos < 0.0001 + 1e-12     # counts: the reading floors
    assert v == pytest.approx(2.0, rel=0.01)
    # the simulator was not scheduled for 15 ms: the speed is taken over the gap
    _, v = enc.read(64, 2.0 * 0.064)
    assert v == pytest.approx(2.0, rel=0.01)
    # a belt that stands reads zero
    for t_ms in range(65, 90):
        _, v = enc.read(t_ms, 0.128)
    assert v == 0.0


# -- ground truth -------------------------------------------------------------------

class Belt2Tee:
    """Stands in for the belt simulator behind the relay: sends to a TeeLink."""

    def __init__(self, truth: str) -> None:
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind(("127.0.0.1", 0))
        self.mav = mav.MAVLink(None, srcSystem=1, srcComponent=1)
        self.link = TeeLink(0, self.sock.getsockname()[1], truth=truth)
        self.to = self.link.sock.getsockname()

    def odometry(self, t_us: int, x: float,
                 estimator: int = mav.MAV_ESTIMATOR_TYPE_MOCAP) -> None:
        msg = self.mav.odometry_encode(
            t_us, mav.MAV_FRAME_LOCAL_NED, mav.MAV_FRAME_LOCAL_NED, x, 0.0, 0.0,
            [1.0, 0.0, 0.0, 0.0], 2.0, 0.0, 0.0, 0.0, 0.0, 0.0, NAN_COV, NAN_COV, 0,
            estimator, 100)
        self.sock.sendto(msg.pack(self.mav), self.to)

    def hil_state(self, t_us: int) -> None:
        msg = self.mav.hil_state_quaternion_encode(
            t_us, [1.0, 0.0, 0.0, 0.0], 0.0, 0.0, 0.0, 473977430, 85455944, 489400,
            0, 0, 0, 0, 0, 0, 0, 0)
        self.sock.sendto(msg.pack(self.mav), self.to)

    def poll(self, want: int = 0) -> list:
        got: list = []
        end = time.monotonic() + (1.0 if want else 0.1)
        while time.monotonic() < end and (len(got) < want or not want):
            got += self.link.poll()[1]
            time.sleep(0.005)
        return got


def test_odometry_of_the_simulator_is_the_belt_truth_and_nothing_else_is() -> None:
    sim = Belt2Tee("odometry")
    sim.odometry(1_000_000, 0.123456)
    sim.odometry(1_010_000, 0.5, estimator=mav.MAV_ESTIMATOR_TYPE_VIO)   # not the simulator
    sim.hil_state(1_015_000)                                             # not this scene's
    sim.odometry(1_020_000, 0.163456)
    got = sim.poll(want=2)
    assert [s.t_us for s in got] == [1_000_000, 1_020_000]
    assert got[0].n == pytest.approx(0.123456, abs=1e-6)    # float metres, not 1e-7 degrees
    assert got[1].vn == pytest.approx(2.0)

    drone = Belt2Tee("hil_state")
    drone.odometry(1_000_000, 0.1)
    assert drone.poll() == []


# -- the belt generator -------------------------------------------------------------

def test_a_belt_is_the_same_for_a_seed_and_its_items_lie_apart(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    cfg = load_config(SORTER)
    cfg["field"] = dict(cfg["field"], n_range_m=[0.0, 3.0])
    monkeypatch.setattr(belt_field, "field_dir", lambda name: tmp_path / name)
    a = json.loads((belt_field.generate(cfg, "a", 7) / "truth.json").read_text())
    b = json.loads((belt_field.generate(cfg, "b", 7) / "truth.json").read_text())
    c = json.loads((belt_field.generate(cfg, "c", 8) / "truth.json").read_text())
    assert a["weeds"] == b["weeds"] and a["crops"] == b["crops"]
    png = [(tmp_path / k / "ortho.png").read_bytes() for k in ("a", "b")]
    assert png[0] == png[1]
    assert a["weeds"] != c["weeds"]
    assert a["weeds"] and a["crops"]

    e0, e1 = cfg["field"]["e_range_m"]
    gap = float(cfg["field"]["min_gap_m"])
    items = a["weeds"] + a["crops"]
    for i, p in enumerate(items):
        assert e0 + p["r"] - 2e-4 <= p["e"] <= e1 - p["r"] + 2e-4      # on the belt
        for q in items[i + 1:]:
            assert math.hypot(p["n"] - q["n"], p["e"] - q["e"]) >= p["r"] + q["r"] + gap - 3e-4


def test_the_colour_detector_finds_the_defects_and_only_them(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import cv2

    cfg = load_config(SORTER)
    cfg["field"] = dict(cfg["field"], n_range_m=[0.0, 3.0])
    monkeypatch.setattr(belt_field, "field_dir", lambda name: tmp_path / name)
    out = belt_field.generate(cfg, "d", 3)
    truth = json.loads((out / "truth.json").read_text())
    img = cv2.imread(str(out / "ortho.png"))
    dets = HsvDetector(cfg).detect(img)
    px_m, on, oe = truth["px_m"], truth["origin"]["n_m"], truth["origin"]["e_m"]
    found = [(on + d.y * px_m, oe + d.x * px_m) for d in dets]
    assert len(found) == len(truth["weeds"]) > 0
    for w in truth["weeds"]:
        assert min(math.hypot(n - w["n"], e - w["e"]) for n, e in found) < 0.002
