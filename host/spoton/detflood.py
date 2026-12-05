"""Detection flood for experiment E5: many valid SPOT DET datagrams per second.

The detections are well formed but carry class "crop", which the planner ignores, so
the flood loads the receive path (bridge det_rx -> spraysched) without asking for any
spray. What is measured is SpotOn's own behaviour under that load: detections
dropped, and whether the weeds of the real detector are still hit.

Usage: python -m spoton.detflood --seconds 15 [--rate 20000] [--guest-ip IP]
"""

from __future__ import annotations

import argparse
import socket
import time

from . import proto
from .config import load_config
from .hostclock import steady_ns


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--config", default=None)
    ap.add_argument("--guest-ip", default=None)
    ap.add_argument("--seconds", type=float, default=15.0)
    ap.add_argument("--rate", type=float, default=20000.0, help="datagrams per second")
    ap.add_argument("--dets", type=int, default=1, help="detections per datagram")
    args = ap.parse_args()

    cfg = load_config(args.config)
    guest = (args.guest_ip or cfg["network"]["guest_ip"], int(cfg["network"]["guest_spot_port"]))
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    dets = [proto.Detection(0.0, 0.0, 0.05, 0.99, 0x7F000000 + i, proto.CLS_CROP)
            for i in range(max(1, min(args.dets, proto.DET_MAX)))]
    payload = proto.pack_det(0, 0, 0, 0, dets)

    batch = max(1, int(args.rate / 1000.0))  # send in 1 ms batches
    t0 = steady_ns() / 1e9
    sent = 0
    while (now := steady_ns() / 1e9) - t0 < args.seconds:
        due = int((now - t0) * args.rate)
        for _ in range(min(due - sent, batch * 20)):
            try:
                sock.sendto(payload, guest)
            except OSError:
                pass
            sent += 1
        time.sleep(0.0005)
    dt = steady_ns() / 1e9 - t0
    print(f"detflood: {sent} datagrams in {dt:.1f} s ({sent / dt:.0f}/s) to {guest[0]}:{guest[1]}",
          flush=True)


if __name__ == "__main__":
    main()
