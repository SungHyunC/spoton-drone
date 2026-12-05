"""The limits of the pre-flight clock check (host/spoton/clockcheck.py)."""

from __future__ import annotations

from typing import Any

import numpy as np
from spoton import clockcheck

CFG: dict[str, Any] = {"clockcheck": {"host_max_ppm": 500, "guest_max_ppm": 1000}}


def result(host: float, lo: float, hi: float, guest: float | None = None,
           datagrams: int = 40) -> dict[str, Any]:
    out: dict[str, Any] = {"host": {"rate_ppm": host, "window_min_ppm": lo, "window_max_ppm": hi}}
    if guest is not None or datagrams < 10:
        out["guest"] = {"status_datagrams": datagrams}
        if guest is not None:
            out["guest"]["rate_ppm"] = guest
    return out


def test_steady_clocks_pass() -> None:
    r = result(12.0, -30.0, 41.0, guest=-180.0)
    ok, lines = clockcheck.judge(r, CFG)
    assert ok and r["ok"] and r["host"]["ok"] and r["guest"]["ok"]
    assert all("FAIL" not in line for line in lines)


def test_one_bad_window_fails_the_host() -> None:
    # the mean looks fine, but the rate changed inside the measurement
    r = result(100.0, -2900.0, 700.0, guest=50.0)
    ok, lines = clockcheck.judge(r, CFG)
    assert not ok and not r["host"]["ok"] and r["guest"]["ok"]
    assert any("systemd-timesyncd" in line for line in lines)


def test_guest_off_by_percent_fails_and_asks_for_a_restart() -> None:
    r = result(5.0, 0.0, 10.0, guest=-20500.0)
    ok, lines = clockcheck.judge(r, CFG)
    assert not ok and r["host"]["ok"] and not r["guest"]["ok"]
    assert any("run_qnx_vm.sh" in line for line in lines)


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
