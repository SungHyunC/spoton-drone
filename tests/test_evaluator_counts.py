"""How the evaluator counts things in the recorded streams (host/spoton/evaluator.py)."""

from __future__ import annotations

from spoton import proto
from spoton.evaluator import build_intervals, count_events, counter_gain


def edge(t_ms: float, bank: int, nozzle: int, state: int, cause: int) -> dict[str, float]:
    return {"qnx_ns": t_ms * 1e6, "px4_us_est": t_ms * 1e3, "window_id": 0, "planned_s_m": 0.0,
            "u_n": 1.0, "u_e": 0.0, "bank": bank, "nozzle": nozzle, "state": state,
            "cause": cause}


def test_counter_gain_ignores_what_was_counted_before_the_recording() -> None:
    assert counter_gain([170, 170, 171, 175]) == 5


def test_counter_gain_survives_a_scheduler_restart() -> None:
    # 3 more before the restart, then the new scheduler counts 2 and 4 more
    assert counter_gain([10, 13, 2, 6]) == 3 + 2 + 4


def test_counter_gain_of_short_streams() -> None:
    assert counter_gain([]) == 0
    assert counter_gain([7]) == 0


def test_one_watchdog_trip_is_one_event_whatever_it_closes() -> None:
    # the driver closes bank after bank, a few microseconds apart
    edges = [edge(1000.000, 0, 0, 0, proto.CAUSE_WATCHDOG),
             edge(1000.000, 0, 1, 0, proto.CAUSE_WATCHDOG),
             edge(1000.004, 1, 1, 0, proto.CAUSE_WATCHDOG),
             edge(1000.007, 2, 0, 0, proto.CAUSE_WATCHDOG),
             edge(4000.000, 0, 2, 0, proto.CAUSE_WATCHDOG),
             edge(4000.100, 0, 3, 0, proto.CAUSE_PLAN)]
    assert count_events(edges, proto.CAUSE_WATCHDOG) == 2
    assert count_events(edges, proto.CAUSE_CTRL_GONE) == 0


def test_interval_closed_by_the_driver_keeps_its_cause() -> None:
    edges = [edge(100.0, 0, 1, 1, proto.CAUSE_PLAN),
             edge(130.0, 0, 1, 0, proto.CAUSE_CTRL_GONE),
             edge(500.0, 0, 1, 1, proto.CAUSE_PLAN)]          # never closed: ends with the run
    ivs = build_intervals(edges, t_end_us=900e3)
    assert [(iv.cause_on, iv.cause_off, iv.closed) for iv in ivs] == [
        (proto.CAUSE_PLAN, proto.CAUSE_CTRL_GONE, True),
        (proto.CAUSE_PLAN, proto.CAUSE_STOP, False)]
    assert ivs[0].t_off_us - ivs[0].t_on_us == 30e3
