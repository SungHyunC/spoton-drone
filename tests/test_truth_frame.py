"""One ground-truth frame for every host process (host/spoton/mavio.py, TeeLink) and the
check of it after a flight (host/spoton/evaluator.py, truth_frame)."""

from __future__ import annotations

import math
import socket
import time
from pathlib import Path

import numpy as np
from pymavlink.dialects.v20 import common as mav
from spoton.evaluator import Evaluator
from spoton.mavio import TeeLink
from spoton.traj import EARTH_RADIUS_M, POSE_COLUMNS, Traj

LAT0, LON0 = 47.3977430, 8.5455944      # the estimator's origin in the tests


class Px4:
    """Stands in for PX4 behind the relay: sends to a TeeLink, receives what it asks."""

    def __init__(self) -> None:
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind(("127.0.0.1", 0))
        self.sock.settimeout(2.0)
        self.mav = mav.MAVLink(None, srcSystem=1, srcComponent=1)
        self.link = TeeLink(0, self.sock.getsockname()[1])
        self.to = self.link.sock.getsockname()

    def send(self, msg: mav.MAVLink_message) -> None:
        self.sock.sendto(msg.pack(self.mav), self.to)

    def truth(self, t_us: int, north_m: float) -> None:
        lat = LAT0 + math.degrees(north_m / EARTH_RADIUS_M)
        self.send(self.mav.hil_state_quaternion_encode(
            t_us, [1.0, 0.0, 0.0, 0.0], 0.0, 0.0, 0.0, int(round(lat * 1e7)),
            int(round(LON0 * 1e7)), 489400, 0, 0, 0, 0, 0, 0, 0, 0))

    def poll(self, want: int = 0) -> list:
        """Poll the link until it has returned `want` true samples (or for 50 ms)."""
        got: list = []
        end = time.monotonic() + (1.0 if want else 0.05)
        while time.monotonic() < end and (len(got) < want or not want):
            got += self.link.poll()[1]
            time.sleep(0.005)
        return got


def test_the_origin_is_asked_for_and_home_is_not_taken_for_it() -> None:
    px4 = Px4()
    # the first home of a flight: a raw GPS fix 5 cm east of the estimator's origin
    lon_home = LON0 + math.degrees(0.05 / (EARTH_RADIUS_M * math.cos(math.radians(LAT0))))
    px4.send(px4.mav.home_position_encode(int(LAT0 * 1e7), int(lon_home * 1e7), 489400, 0.0, 0.0,
                                          0.0, [1.0, 0.0, 0.0, 0.0], 0.0, 0.0, 0.0))
    px4.truth(1_000_000, 0.0)
    assert px4.poll() == []
    assert px4.link.origin is None and px4.link.truth is None

    # meanwhile the link has asked PX4 for the origin
    asked = px4.mav.parse_buffer(px4.sock.recv(4096)) or []
    assert [m.get_type() for m in asked] == ["COMMAND_LONG"]
    assert asked[0].command == mav.MAV_CMD_REQUEST_MESSAGE
    assert int(asked[0].param1) == mav.MAVLINK_MSG_ID_GPS_GLOBAL_ORIGIN

    # the answer puts the truth that was waiting, and what follows, in the estimate's frame
    px4.send(px4.mav.gps_global_origin_encode(int(round(LAT0 * 1e7)), int(round(LON0 * 1e7)),
                                              489400))
    px4.truth(1_020_000, 2.0)
    got = px4.poll(want=2)
    assert [s.t_us for s in got] == [1_000_000, 1_020_000]
    assert abs(got[0].n) < 0.006 and abs(got[0].e) < 0.006      # 1e-7 degree is about 1 cm
    assert abs(got[1].n - 2.0) < 0.006
    assert px4.link.origin_source == "GPS_GLOBAL_ORIGIN" and px4.link.origin_changes == 0

    # the same origin again changes nothing; another one is counted and not adopted
    px4.send(px4.mav.gps_global_origin_encode(int(round(LAT0 * 1e7)), int(round(LON0 * 1e7)),
                                              489400))
    px4.send(px4.mav.gps_global_origin_encode(int(round(LAT0 * 1e7)) + 90, int(round(LON0 * 1e7)),
                                              489400))
    px4.truth(1_040_000, 2.0)
    got = px4.poll(want=1)
    assert abs(got[0].n - 2.0) < 0.006
    assert px4.link.origin_changes == 1


def frame_evaluator(tmp_path: Path, shift_n_m: float, n_weeds: int = 30) -> Evaluator:
    """A flight north at 5 m/s whose estimate is 3 cm behind and 2 cm right of the truth.
    Every weed is reported once, moved by that error as perception would, and by
    `shift_n_m` more: the offset of perception's truth frame from the recorder's."""
    t = np.arange(0.0, 20e6, 1e4)
    truth = np.zeros((len(t), len(POSE_COLUMNS)))
    truth[:, 0], truth[:, 1], truth[:, 4] = t, 5.0 * t / 1e6, 5.0
    est = truth.copy()
    est[:, 1] -= 0.03
    est[:, 2] += 0.02
    np.savetxt(tmp_path / "est.csv", est, delimiter=",", header=",".join(POSE_COLUMNS),
               comments="")
    weeds = [{"id": i + 1, "n": 10.0 + 2.5 * i, "e": 0.3 * ((i % 5) - 2), "r": 0.06}
             for i in range(n_weeds)]
    with open(tmp_path / "det.csv", "w", encoding="utf-8") as f:
        f.write("capture_px4_us,frame_id,det_id,n,e,r,conf\n")
        for i, w in enumerate(weeds):
            capture_us = (w["n"] - 3.5) / 5.0 * 1e6      # seen 3.5 m ahead
            f.write(f"{capture_us:.0f},{i},{i + 1},{w['n'] - 0.03 + shift_n_m:.4f},"
                    f"{w['e'] + 0.02:.4f},0.06,0.9\n")
    ev = object.__new__(Evaluator)
    ev.run_dir = tmp_path
    ev.cfg = {"framecheck": {"max_offset_cm": 1.5, "min_detections": 20}}
    ev.truth_field = {"weeds": weeds}
    ev.traj = Traj(truth)
    ev.truth_is_estimate = False
    return ev


def test_an_error_of_the_estimate_is_not_an_offset_of_the_frame(tmp_path: Path) -> None:
    r = frame_evaluator(tmp_path, 0.0).truth_frame()
    assert r is not None and r["ok"] is True and r["detections"] == 30
    assert abs(r["north_cm"]) < 0.01 and abs(r["east_cm"]) < 0.01


def test_perception_in_another_frame_than_the_recorder_fails(tmp_path: Path) -> None:
    r = frame_evaluator(tmp_path, -0.044).truth_frame()
    assert r is not None and r["ok"] is False
    assert abs(r["north_cm"] + 4.4) < 0.01 and abs(r["east_cm"]) < 0.01


def test_too_few_detections_give_no_verdict(tmp_path: Path) -> None:
    r = frame_evaluator(tmp_path, -0.044, n_weeds=8).truth_frame()
    assert r is not None and r["ok"] is None and r["north_cm"] is None and r["detections"] == 8
