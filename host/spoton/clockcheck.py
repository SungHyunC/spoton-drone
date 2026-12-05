"""Check that the clocks of the test bed are steady enough for a run.

SpotOn maps autopilot timestamps onto the scheduler's clock (qnx/common/clocksync.c). On
real hardware both clocks are crystal driven and differ by parts per million. In the
test bed PX4 takes its time from the Linux host's CLOCK_MONOTONIC, which a time service
may slew, and the guest fixes the frequency of its clock when it boots, with virtual
timers that follow the same host clock. A host clock that is steered by whole percent
(seen on WSL2, where two services corrected it against each other) therefore disturbs
both sides in a way no pair of physical clocks would. This is a property of the host,
not of the guest system.

  host   rate of CLOCK_MONOTONIC against CLOCK_MONOTONIC_RAW (which is never slewed)
  guest  rate of the scheduler's clock against the host clock, from STATUS datagrams
         (needs the guest processes running; skipped with --no-guest)

Usage: python -m spoton.clockcheck [--seconds 4] [--no-guest] [--json FILE]
Exit status 0 when every rate is within its limit (config section "clockcheck").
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

STA_NANO = 0x2000
NOMINAL_TICK_US = 10000       # kernel "tick" at USER_HZ = 100

HOST_ADVICE = (
    "A time service is steering the host clock. Let only one service discipline it. On "
    "WSL2 the kernel already follows the Windows clock, so stop the distribution's own "
    "NTP client:  sudo systemctl disable --now systemd-timesyncd"
)
GUEST_ADVICE = (
    "The guest fixed its clock frequency at boot. Restart it while the host clock is "
    "steady:  scripts/run_qnx_vm.sh stop && scripts/run_qnx_vm.sh start && "
    "scripts/qnx_ctl.sh start"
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


def measure(seconds: float, status_port: int | None) -> dict[str, Any]:
    """Sample the host clocks, and the scheduler clock from STATUS datagrams, for a while."""
    raw_id = getattr(time, "CLOCK_MONOTONIC_RAW", None)
    if raw_id is None:
        raise RuntimeError("no CLOCK_MONOTONIC_RAW on this system (run this on the Linux host)")
    sock: socket.socket | None = None
    if status_port is not None:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.bind(("0.0.0.0", status_port))
        sock.settimeout(0.05)
    pairs: list[tuple[int, int]] = []
    guest: list[tuple[int, int]] = []
    before = kernel_discipline()
    t_end = time.monotonic() + seconds
    while time.monotonic() < t_end:
        raw0 = time.clock_gettime_ns(raw_id)
        mono = time.monotonic_ns()
        raw1 = time.clock_gettime_ns(raw_id)
        pairs.append(((raw0 + raw1) // 2, mono))
        if sock is None:
            time.sleep(0.05)
            continue
        try:
            data, _ = sock.recvfrom(2048)
        except TimeoutError:
            continue
        rx = time.monotonic_ns()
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
        if len(guest) >= 10:
            a = np.array(guest, dtype=np.float64)
            # Transport delay only adds; a straight line through all points is close
            # enough to tell parts per thousand from parts per million.
            g["rate_ppm"] = _ppm(float(np.polyfit(a[:, 0] - a[0, 0], a[:, 1] - a[0, 1], 1)[0]))
        out["guest"] = g
    return out


def judge(result: dict[str, Any], cfg: dict[str, Any]) -> tuple[bool, list[str]]:
    """Apply the limits; returns (ok, report lines) and marks the result in place."""
    lim = cfg.get("clockcheck", {})
    host_max = float(lim.get("host_max_ppm", 500.0))
    guest_max = float(lim.get("guest_max_ppm", 1000.0))
    lines: list[str] = []
    host = result["host"]
    worst = max(abs(host["rate_ppm"]), abs(host["window_min_ppm"]), abs(host["window_max_ppm"]))
    host["ok"] = bool(worst <= host_max)
    lines.append(f"host clock: CLOCK_MONOTONIC runs {host['rate_ppm']:+.0f} ppm against "
                 f"CLOCK_MONOTONIC_RAW (1 s windows {host['window_min_ppm']:+.0f} .. "
                 f"{host['window_max_ppm']:+.0f} ppm), limit {host_max:.0f} ppm -> "
                 f"{'ok' if host['ok'] else 'FAIL'}")
    k = host.get("kernel")
    if k is not None:
        lines.append(f"  kernel clock discipline: tick {k['tick_us']} us "
                     f"({k['tick_ppm']:+.0f} ppm), frequency {k['freq_ppm']:+.1f} ppm, "
                     f"offset being slewed {k['offset_ms']:+.1f} ms")
    if not host["ok"]:
        lines.append("  " + HOST_ADVICE)
    ok = host["ok"]
    guest = result.get("guest")
    if guest is not None:
        if "rate_ppm" not in guest:
            guest["ok"] = False
            lines.append(f"guest clock: only {guest['status_datagrams']} STATUS datagrams, "
                         "is the scheduler running (scripts/qnx_ctl.sh status)? -> FAIL")
        else:
            guest["ok"] = bool(abs(guest["rate_ppm"]) <= guest_max)
            lines.append(f"guest clock: the scheduler's clock runs {guest['rate_ppm']:+.0f} ppm "
                         f"against the host clock, limit {guest_max:.0f} ppm -> "
                         f"{'ok' if guest['ok'] else 'FAIL'}")
            if not guest["ok"]:
                lines.append("  " + (GUEST_ADVICE if host["ok"] else
                                     "Fix the host clock first, then restart the guest."))
        ok = ok and guest["ok"]
    result["ok"] = bool(ok)
    return bool(ok), lines


def check(cfg: dict[str, Any], guest: bool = True,
          seconds: float | None = None) -> tuple[bool, dict[str, Any], list[str]]:
    """Measure and judge; the entry point for the runner."""
    lim = cfg.get("clockcheck", {})
    secs = float(seconds if seconds is not None else lim.get("seconds", 4.0))
    port = int(cfg["network"]["host_spot_port"]) if guest else None
    result = measure(secs, port)
    ok, lines = judge(result, cfg)
    return ok, result, lines


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--config", default=None)
    ap.add_argument("--seconds", type=float, default=None)
    ap.add_argument("--no-guest", action="store_true", help="check the host clock only")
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
