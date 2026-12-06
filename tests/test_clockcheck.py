"""The checks of the test bed's clocks (host/spoton/clockcheck.py, evaluator.clock_quality)."""

from __future__ import annotations

from typing import Any

import numpy as np
from spoton import clockcheck
from spoton.evaluator import CLOCK_LEAD_NS, clock_quality, clock_window

CFG: dict[str, Any] = {"clockcheck": {"guest_max_ppm": 200}}


def result(host: float, lo: float, hi: float, guest: float | None = None,
           datagrams: int = 40) -> dict[str, Any]:
    out: dict[str, Any] = {"host": {"rate_ppm": host, "window_min_ppm": lo, "window_max_ppm": hi}}
    if guest is not None or datagrams < 10:
        out["guest"] = {"status_datagrams": datagrams}
        if guest is not None:
            out["guest"]["rate_ppm"] = guest
    return out


def stream(seconds: float, hz: float, rate_ppm: float, seed: int = 1,
           delay_ms: float = 0.3) -> tuple[np.ndarray, np.ndarray]:
    """(host receive ns, remote timestamp ns) of a datagram stream with random delay."""
    rng = np.random.default_rng(seed)
    t = np.arange(0.0, seconds * 1e9, 1e9 / hz)
    src = 5e12 + t * (1.0 + rate_ppm * 1e-6)
    return 1e12 + t + rng.exponential(delay_ms * 1e6, len(t)), src


def test_guest_within_the_limit_passes() -> None:
    r = result(12.0, -30.0, 41.0, guest=-180.0)
    ok, lines = clockcheck.judge(r, CFG)
    assert ok and r["ok"] and r["guest"]["ok"]
    assert all("FAIL" not in line for line in lines)


def test_a_steered_host_clock_is_reported_but_does_not_fail() -> None:
    # nothing that enters a result is timed with CLOCK_MONOTONIC any more
    r = result(100.0, -19000.0, 7000.0, guest=3.0)
    ok, lines = clockcheck.judge(r, CFG)
    assert ok and r["guest"]["ok"]
    assert any("-19000" in line and "does not use it" in line for line in lines)


def test_guest_off_by_percent_fails_and_says_how_to_start_it() -> None:
    r = result(5.0, 0.0, 10.0, guest=5813.0)
    ok, lines = clockcheck.judge(r, CFG)
    assert not ok and not r["guest"]["ok"]
    assert any("run_qnx_vm.sh" in line and "invtsc" in line for line in lines)


def test_missing_status_stream_fails() -> None:
    r = result(5.0, 0.0, 10.0, datagrams=0)
    ok, _ = clockcheck.judge(r, CFG)
    assert not ok and not r["guest"]["ok"]


def test_host_only_check_ignores_the_guest() -> None:
    r = result(5.0, 0.0, 10.0)
    ok, _ = clockcheck.judge(r, CFG)
    assert ok and "guest" not in r


def test_window_rates() -> None:
    x = np.arange(0.0, 3.01e9, 0.05e9)
    y = x * (1.0 + 250e-6)
    rates = clockcheck._window_rates(x, y, 1e9)
    assert len(rates) == 3
    assert all(abs(r - 250.0) < 0.5 for r in rates)


def test_source_rate_is_read_through_transport_delay() -> None:
    rx, src = stream(6.0, 20.0, rate_ppm=5813.0)
    rate = clockcheck.source_rate_ppm(rx, src)
    assert rate is not None and abs(rate - 5813.0) < 100.0
    rx, src = stream(6.0, 20.0, rate_ppm=0.0)
    rate = clockcheck.source_rate_ppm(rx, src)
    assert rate is not None and abs(rate) < 100.0


def test_source_rate_needs_a_few_seconds() -> None:
    rx, src = stream(1.0, 20.0, rate_ppm=0.0)
    assert clockcheck.source_rate_ppm(rx, src) is None


def test_clock_quality_of_an_even_clock() -> None:
    rx, src = stream(60.0, 50.0, rate_ppm=40.0)
    q = clock_quality(rx, src, 0.5e9, rx.min(), rx.max())
    assert q is not None
    assert abs(q["rate_ppm"] - 40.0) < 10.0
    assert q["wander_ms"] < 0.2


def test_clock_quality_sees_a_clock_that_stalled() -> None:
    # the simulated autopilot loses 60 ms halfway: its timestamps fall behind for good
    rx, src = stream(60.0, 50.0, rate_ppm=0.0)
    src = np.where(rx - rx.min() > 30e9, src - 60e6, src)
    q = clock_quality(rx, src, 0.5e9, rx.min(), rx.max())
    assert q is not None and q["wander_ms"] > 20.0
    # ...and the part of the recording before the stall is fine
    early = clock_quality(rx, src, 0.5e9, rx.min(), rx.min() + 29e9)
    assert early is not None and early["wander_ms"] < 0.2


def test_clock_quality_of_a_short_stream() -> None:
    rx, src = stream(1.0, 50.0, rate_ppm=0.0)
    assert clock_quality(rx, src, 0.5e9, rx.min(), rx.max()) is None


def test_clock_quality_judges_whole_blocks_only() -> None:
    # the stream ends 0.2 s into a block, and what is in that piece are stamps that were
    # 4 ms old when their messages left: no sign of a clock that fell behind
    rx, src = stream(60.2, 50.0, rate_ppm=0.0)
    src = np.where(rx - rx.min() >= 60.0e9, src - 4e6, src)
    q = clock_quality(rx, src, 0.5e9, rx.min(), rx.max())
    assert q is not None and q["wander_ms"] < 0.2


def test_clock_quality_sees_a_step_just_before_the_end_of_the_window() -> None:
    # the block that holds the end of the window still has arrivals from before the step,
    # so the step shows in the block after it
    rx, src = stream(60.0, 50.0, rate_ppm=0.0)
    src = np.where(rx - rx.min() > 40.1e9, src - 60e6, src)
    q = clock_quality(rx, src, 0.5e9, rx.min(), rx.min() + 40.2e9)
    assert q is not None and q["wander_ms"] > 20.0


def test_clock_window_reaches_back_as_far_as_the_bridge_remembers() -> None:
    edges = np.array([200e9, 260e9])
    lo, hi = clock_window(edges, np.arange(100e9, 300e9, 0.05e9))
    assert lo == 200e9 - CLOCK_LEAD_NS and hi == 260e9
    assert CLOCK_LEAD_NS >= 65e9     # qnx/common/clocksync.h: 64 blocks of 1 s and the current one
    # ...but not before the first TIMESYNC of the recording: the bridge's map starts over there
    lo, _ = clock_window(edges, np.arange(150e9, 300e9, 0.05e9))
    assert lo == 150e9
    lo, _ = clock_window(edges, np.array([]))
    assert lo == 200e9 - CLOCK_LEAD_NS


def test_a_step_long_before_the_first_edge_is_judged() -> None:
    # the simulated autopilot loses 57 ms 5 s into the recording and the first valve edge
    # comes at 45 s: the bridge still holds the blocks from before the step then, and its
    # clock offset is 57 ms off
    rx, src = stream(120.0, 50.0, rate_ppm=0.0)
    src = np.where(rx - rx.min() > 5e9, src - 57e6, src)
    lo, hi = clock_window(np.array([rx.min() + 45e9, rx.min() + 110e9]), rx)
    q = clock_quality(rx, src, 0.5e9, lo, hi)
    assert q is not None and q["wander_ms"] > 50.0
    # ...with the first edge at 80 s those blocks have left the bridge's map
    lo, hi = clock_window(np.array([rx.min() + 80e9, rx.min() + 110e9]), rx)
    q = clock_quality(rx, src, 0.5e9, lo, hi)
    assert q is not None and q["wander_ms"] < 0.2
