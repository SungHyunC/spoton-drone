"""Check the clocks of the test bed before a run.

SpotOn maps autopilot timestamps onto the scheduler's clock (qnx/common/clocksync.c). On
real hardware both clocks are crystal driven: each runs evenly, and the two differ by
parts per million. The test bed has to offer the same. It has three clocks:

  autopilot  PX4's simulated clock. The patched lockstep loop takes its pace from the
             host's CLOCK_MONOTONIC_RAW (third_party/px4/sih_realtime_pacing.patch).
  scheduler  the QNX guest's clock, which counts the processor's time stamp counter
             (TSC). QEMU tells the guest the frequency of that counter when it offers
             an invariant TSC (scripts/run_qnx_vm.sh). A guest that is not told
             measures the frequency once, at boot, against an emulated timer, and is
             then off by whatever the host's clock was off at that moment.
  recorder   receive timestamps on the host, CLOCK_MONOTONIC_RAW (hostclock.py).

None of them is the host's CLOCK_MONOTONIC or wall clock, which time services steer.
On the WSL2 development host two services corrected that clock against each other, by
up to 2 % for seconds at a time, and before the test bed was moved off it no flight was
usable. This is a property of the host, not of the guest system.

  guest  rate of the scheduler's clock against the host's raw clock, from STATUS
         datagrams (needs the guest processes running; skipped with --no-guest).
         This is what passes or fails.
  host   how hard the steered clock is being steered. Reported only: nothing that
         enters a result uses it.

The autopilot's clock is judged after the flight, from the recording
(evaluator.clock_quality, "clocks" in metrics.json).

Usage: python -m spoton.clockcheck [--seconds 6] [--no-guest] [--json FILE]
Exit status 0 when the guest's clock is within its limit (config section "clockcheck").
"""

from __future__ import annotations

import argparse
import ctypes
import json
import socket
import sys
import time
from typing import Any

import numpy as np

from . import proto
from .config import load_config
from .hostclock import RAW_ID, steady_ns
from .traj import ClockMap

STA_NANO = 0x2000
NOMINAL_TICK_US = 10000       # kernel "tick" at USER_HZ = 100
BLOCK_NS = 0.5e9              # lower envelope of the STATUS arrivals: one point per block
MIN_BLOCKS = 4

GUEST_ADVICE = (
    "The guest's clock does not run at the rate of the host's raw clock, so it was not "
    "told the frequency of its counter. Start it with scripts/run_qnx_vm.sh, which asks "
    "QEMU for an invariant TSC (-cpu host,+invtsc), and check that QEMU did not warn "
    "that the host lacks the feature:  scripts/run_qnx_vm.sh stop && "
    "scripts/run_qnx_vm.sh start && scripts/qnx_ctl.sh start"
)


class _Timex(ctypes.Structure):
    """Leading part of struct timex (x86_64 and aarch64 Linux); the rest is not read."""

    _fields_ = [("modes", ctypes.c_uint), ("offset", ctypes.c_long), ("freq", ctypes.c_long),
                ("maxerror", ctypes.c_long), ("esterror", ctypes.c_long),
                ("status", ctypes.c_int), ("constant", ctypes.c_long),
                ("precision", ctypes.c_long), ("tolerance", ctypes.c_long),
                ("time_sec", ctypes.c_long), ("time_usec", ctypes.c_long),
                ("tick", ctypes.c_long), ("rest", ctypes.c_byte * 160)]


def kernel_discipline() -> dict[str, float | int] | None:
    """The kernel's clock discipline state (read only), or None where there is none."""
    try:
        tx = _Timex()
        if ctypes.CDLL(None, use_errno=True).adjtimex(ctypes.byref(tx)) < 0:
            return None
    except (OSError, AttributeError, TypeError):
        return None
    unit_ms = 1e-6 if tx.status & STA_NANO else 1e-3
    return {
        "tick_us": int(tx.tick),
        "tick_ppm": (tx.tick - NOMINAL_TICK_US) * 1e6 / NOMINAL_TICK_US,
        "freq_ppm": round(tx.freq / 65536.0, 3),
        "offset_ms": round(tx.offset * unit_ms, 3),
        "status": int(tx.status),
    }


def _ppm(rate: float) -> float:
    return round((rate - 1.0) * 1e6, 1)


def _window_rates(x: np.ndarray, y: np.ndarray, window_ns: float) -> list[float]:
    """Rate of y against x in consecutive windows of x, as ppm away from 1."""
    out: list[float] = []
    start = 0
    for i in range(1, len(x)):
        if x[i] - x[start] >= window_ns:
            out.append(_ppm((y[i] - y[start]) / (x[i] - x[start])))
            start = i
    return out


def source_rate_ppm(t_local_ns: np.ndarray, t_src_ns: np.ndarray,
                    block_ns: float = BLOCK_NS) -> float | None:
    """Rate of a remote clock against the local one, in ppm away from equal.

    The pairs are (local receive time, remote send time) of datagrams. Transport delay
    only ever adds to the receive time, so the rate is read from the datagrams that
    were delayed least (ClockMap). None when they span too little time to tell.
    """
    t_local_ns = np.asarray(t_local_ns, dtype=np.float64)
    if len(t_local_ns) < 2 or t_local_ns.max() - t_local_ns.min() < MIN_BLOCKS * block_ns:
        return None
    return round(-ClockMap(t_local_ns, t_src_ns, block=block_ns).slope * 1e6, 1)


def measure(seconds: float, status_port: int | None) -> dict[str, Any]:
    """Sample the host clocks, and the scheduler clock from STATUS datagrams, for a while."""
    if RAW_ID is None:
        raise RuntimeError("no CLOCK_MONOTONIC_RAW on this system (run this on the Linux host)")
    sock: socket.socket | None = None
    if status_port is not None:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.bind(("0.0.0.0", status_port))
        sock.settimeout(0.05)
    pairs: list[tuple[int, int]] = []
    guest: list[tuple[int, int]] = []
    before = kernel_discipline()
    t_end = steady_ns() + int(seconds * 1e9)
    while steady_ns() < t_end:
        raw0 = steady_ns()
        mono = time.monotonic_ns()
        raw1 = steady_ns()
        pairs.append(((raw0 + raw1) // 2, mono))
        if sock is None:
            time.sleep(0.05)
            continue
        try:
            data, _ = sock.recvfrom(2048)
        except TimeoutError:
            continue
        rx = steady_ns()
        hdr = proto.parse_hdr(data)
        st = proto.parse_status(data) if hdr is not None and hdr.type == proto.STATUS else None
        if st is not None:
            guest.append((rx, int(st["qnx_ns"])))
    if sock is not None:
        sock.close()

    p = np.array(pairs, dtype=np.float64)
    host: dict[str, Any] = {"rate_ppm": _ppm((p[-1, 1] - p[0, 1]) / (p[-1, 0] - p[0, 0]))}
    windows = _window_rates(p[:, 0], p[:, 1], 1e9) or [host["rate_ppm"]]
    host["window_min_ppm"], host["window_max_ppm"] = min(windows), max(windows)
    if before is not None:
        host["kernel"] = before
    out: dict[str, Any] = {"seconds": seconds, "host": host}
    if status_port is not None:
        g: dict[str, Any] = {"status_datagrams": len(guest)}
        if guest:
            a = np.array(guest, dtype=np.float64)
            rate = source_rate_ppm(a[:, 0], a[:, 1])
            if rate is not None:
                g["rate_ppm"] = rate
        out["guest"] = g
    return out


def judge(result: dict[str, Any], cfg: dict[str, Any]) -> tuple[bool, list[str]]:
    """Apply the limit; returns (ok, report lines) and marks the result in place."""
    lim = cfg.get("clockcheck", {})
    guest_max = float(lim.get("guest_max_ppm", 200.0))
    lines: list[str] = []
    ok = True
    guest = result.get("guest")
    if guest is not None:
        if "rate_ppm" not in guest:
            guest["ok"] = False
            lines.append(f"guest clock: only {guest['status_datagrams']} STATUS datagrams, "
                         "is the scheduler running (scripts/qnx_ctl.sh status)? -> FAIL")
        else:
            guest["ok"] = bool(abs(guest["rate_ppm"]) <= guest_max)
            lines.append(f"guest clock: the scheduler's clock runs {guest['rate_ppm']:+.0f} ppm "
                         f"against the host's raw clock, limit {guest_max:.0f} ppm -> "
                         f"{'ok' if guest['ok'] else 'FAIL'}")
            if not guest["ok"]:
                lines.append("  " + GUEST_ADVICE)
        ok = guest["ok"]
    host = result["host"]
    lines.append(f"host clock: CLOCK_MONOTONIC is steered {host['rate_ppm']:+.0f} ppm away from "
                 f"CLOCK_MONOTONIC_RAW (1 s windows {host['window_min_ppm']:+.0f} .. "
                 f"{host['window_max_ppm']:+.0f} ppm); the test bed does not use it")
    k = host.get("kernel")
    if k is not None:
        lines.append(f"  kernel clock discipline: tick {k['tick_us']} us "
                     f"({k['tick_ppm']:+.0f} ppm), frequency {k['freq_ppm']:+.1f} ppm, "
                     f"offset being slewed {k['offset_ms']:+.1f} ms")
    result["ok"] = bool(ok)
    return bool(ok), lines


def check(cfg: dict[str, Any], guest: bool = True,
          seconds: float | None = None) -> tuple[bool, dict[str, Any], list[str]]:
    """Measure and judge; the entry point for the runner."""
    lim = cfg.get("clockcheck", {})
    secs = float(seconds if seconds is not None else lim.get("seconds", 6.0))
    port = int(cfg["network"]["host_spot_port"]) if guest else None
    result = measure(secs, port)
    ok, lines = judge(result, cfg)
    return ok, result, lines


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--config", default=None)
    ap.add_argument("--seconds", type=float, default=None)
    ap.add_argument("--no-guest", action="store_true",
                    help="only report how the host's clock is steered")
    ap.add_argument("--json", default=None, help="also write the result to this file")
    args = ap.parse_args()
    ok, result, lines = check(load_config(args.config), guest=not args.no_guest,
                              seconds=args.seconds)
    print("\n".join(lines))
    if args.json:
        with open(args.json, "w", encoding="utf-8") as f:
            json.dump(result, f, indent=2)
    print("clock check:", "PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
