"""Commanded edges against the plan (host/spoton/evaluator.py, command_agreement)."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest
from spoton import proto
from spoton.evaluator import Evaluator, Interval
from spoton.traj import POSE_COLUMNS

SPEED = 5.0
PLANNER = {"drift_tau_s": 0.12, "tick_ms": 1, "min_on_s": 0.04, "min_off_s": 0.04,
           "lag_open_s": 0.060, "lag_close_s": 0.040}
NORTH = (1.0, 0.0)


def evaluator(tmp_path: Path) -> Evaluator:
    """An evaluator with just what command_agreement reads: the estimate of a vehicle
    flying north at 5 m/s, starting at n = 0, and the planner's calibration."""
    t = np.arange(0.0, 10e6, 1e4)
    rows = np.zeros((len(t), len(POSE_COLUMNS)))
    rows[:, 0], rows[:, 1], rows[:, 4] = t, SPEED * t / 1e6, SPEED
    np.savetxt(tmp_path / "est.csv", rows, delimiter=",", header=",".join(POSE_COLUMNS),
               comments="")
    ev = object.__new__(Evaluator)
    ev.run_dir = tmp_path
    ev.cfg = {"planner": PLANNER}
    ev.offsets = [-0.75, -0.25, 0.25, 0.75]
    ev.x_boom = 0.0
    return ev


def planned(s_open: float, s_close: float, late_s: float = 0.0, nozzle: int = 1) -> Interval:
    """The interval a perfect scheduler commands for a window, `late_s` behind."""
    t_on = (s_open / SPEED - PLANNER["lag_open_s"] - PLANNER["drift_tau_s"] + late_s) * 1e6
    t_off = (s_close / SPEED - PLANNER["lag_close_s"] - PLANNER["drift_tau_s"] + late_s) * 1e6
    return Interval(0, nozzle, t_on, t_off, proto.CAUSE_PLAN, proto.CAUSE_PLAN, s_open, s_close,
                    NORTH, NORTH)


def test_commands_on_the_plan_have_no_error(tmp_path: Path) -> None:
    r = evaluator(tmp_path).command_agreement([planned(20.0, 20.5), planned(22.0, 23.0)])
    assert r is not None
    assert r["count"] == 4 and r["held_by_valve_protection"] == 0
    assert r["max_abs"] < 0.01


def test_a_late_command_shows_as_distance(tmp_path: Path) -> None:
    # 2 ms late at 5 m/s is 1 cm past the planned coordinate, for both edges
    r = evaluator(tmp_path).command_agreement([planned(20.0, 20.5, late_s=0.002)])
    assert r is not None
    assert r["median"] == pytest.approx(1.0, abs=0.01)
    assert r["max_abs"] == pytest.approx(1.0, abs=0.01)


def test_edges_moved_by_valve_protection_are_counted_apart(tmp_path: Path) -> None:
    # a 10 cm window would be open for 40 ms at this speed: the close is held (min_on)
    short = planned(20.0, 20.1)
    short.t_off_us = short.t_on_us + PLANNER["min_on_s"] * 1e6
    # the next window on the same nozzle opens right after the minimum off-time
    after = planned(20.4, 21.0)
    after.t_on_us = short.t_off_us + PLANNER["min_off_s"] * 1e6
    r = evaluator(tmp_path).command_agreement([short, after])
    assert r is not None
    assert r["held_by_valve_protection"] == 2
    assert r["count"] == 2 and r["max_abs"] < 0.01


def test_edges_not_from_the_plan_are_left_out(tmp_path: Path) -> None:
    iv = planned(20.0, 20.5)
    iv.cause_off = proto.CAUSE_WATCHDOG
    r = evaluator(tmp_path).command_agreement([iv])
    assert r is not None and r["count"] == 1


def test_no_estimate_no_answer(tmp_path: Path) -> None:
    ev = evaluator(tmp_path)
    (tmp_path / "est.csv").unlink()
    assert ev.command_agreement([planned(20.0, 20.5)]) is None
