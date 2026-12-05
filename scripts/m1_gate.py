#!/usr/bin/env python3
"""M1 gate check against the QNX guest (docs/SPEC.md section 11, data path).

  1. STATUS datagrams from the guest reach the host.
  2. Telemetry reaches the scheduler at about the rate the bridge asked PX4 for.
  3. Test detections are all counted, none dropped, none rejected.

Needs the guest processes (scripts/qnx_ctl.sh start), PX4 SIH (scripts/px4_sih.sh
start) and the relay (python -m spoton.mav_relay). No run is started, so the scheduler
counts the detections and ignores them: nothing is sprayed.

Usage: scripts/m1_gate.py [--seconds 5] [--dets 100]
"""

from __future__ import annotations

import argparse
import socket
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "host"))

from spoton import proto  # noqa: E402
from spoton.config import load_config  # noqa: E402


def read_status(sock: socket.socket, seconds: float) -> list[dict[str, float | int]]:
    """Collect the STATUS datagrams that arrive within `seconds`."""
    out: list[dict[str, float | int]] = []
    t_end = time.monotonic() + seconds
    while (left := t_end - time.monotonic()) > 0:
        sock.settimeout(left)
        try:
            data, _ = sock.recvfrom(2048)
        except TimeoutError:
            break
        hdr = proto.parse_hdr(data)
        if hdr is not None and hdr.type == proto.STATUS:
            st = proto.parse_status(data)
            if st is not None:
                out.append(st)
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--seconds", type=float, default=5.0)
    ap.add_argument("--dets", type=int, default=100)
    args = ap.parse_args()

    cfg = load_config(None)
    net = cfg["network"]
    guest = (net["guest_ip"], int(net["guest_spot_port"]))
    want_hz = float(cfg["px4"]["rates_hz"]["LOCAL_POSITION_NED"])
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind(("0.0.0.0", int(net["host_spot_port"])))
    ok = True

    sts = read_status(sock, args.seconds)
    print(f"1. STATUS from the guest: {len(sts)} datagrams in {args.seconds:.0f} s")
    if len(sts) < 2:
        print("   FAIL: no STATUS stream (are the guest processes running?)")
        return 1
    first, last = sts[0], sts[-1]
    dt = (int(last["qnx_ns"]) - int(first["qnx_ns"])) / 1e9
    tel_hz = (int(last["tel_rx"]) - int(first["tel_rx"])) / dt
    tick_hz = (int(last["ticks"]) - int(first["ticks"])) / dt
    print(f"   {(len(sts) - 1) / dt:.1f} STATUS/s, executor {tick_hz:.1f} ticks/s, "
          f"overruns +{int(last['overruns']) - int(first['overruns'])}")
    tel_ok = 0.9 * want_hz <= tel_hz <= 1.1 * want_hz
    ok &= tel_ok
    print(f"2. telemetry at the scheduler: {tel_hz:.1f} Hz (asked PX4 for {want_hz:.0f} Hz), "
          f"age now {float(last['tel_age_ms']):.1f} ms -> {'ok' if tel_ok else 'FAIL'}")

    tx = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    for i in range(args.dets):
        det = proto.Detection(1000.0 + i, 0.0, 0.08, 0.9, i)
        tx.sendto(proto.pack_det(i, 0, 0, i, [det]), guest)
        time.sleep(0.002)
    after = read_status(sock, 1.5)
    if not after:
        print("3. FAIL: STATUS stream stopped")
        return 1
    end = after[-1]
    got = int(end["det_rx"]) - int(last["det_rx"])
    bad = int(end["det_bad"]) - int(last["det_bad"])
    dropped = int(end["det_dropped"]) - int(last["det_dropped"])
    det_ok = got == args.dets and bad == 0 and dropped == 0
    ok &= det_ok
    print(f"3. test detections: sent {args.dets}, counted {got}, rejected {bad}, "
          f"dropped {dropped} -> {'ok' if det_ok else 'FAIL'}")
    print("M1 data path:", "PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
