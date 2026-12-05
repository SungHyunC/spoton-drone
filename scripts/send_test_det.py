#!/usr/bin/env python3
"""Send hand-made SPOT messages to the guest: a bench test without PX4 or a camera.

  send_test_det.py start 7                 START_RUN with run id 7
  send_test_det.py hb                      one detector heartbeat (frame counter = now)
  send_test_det.py det 30.0 0.25 0.08      one weed at north 30 m, east 0.25 m, radius 8 cm
  send_test_det.py stop | alloff
  send_test_det.py fallback stop|blanket
  send_test_det.py bad                     a malformed datagram (must be counted in det_bad)
"""

from __future__ import annotations

import socket
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "host"))

from spoton import proto
from spoton.config import load_config


def main() -> None:
    cfg = load_config(None)
    guest = (cfg["network"]["guest_ip"], int(cfg["network"]["guest_spot_port"]))
    args = sys.argv[1:]
    if not args:
        print(__doc__)
        sys.exit(1)
    seq = int(time.time()) & 0xFFFF
    op = args[0]
    if op == "start":
        run_id = int(args[1]) if len(args) > 1 else 1
        data = proto.pack_cmd(seq, run_id, proto.CMD_START_RUN, 0, run_id)
    elif op == "stop":
        data = proto.pack_cmd(seq, 0, proto.CMD_STOP_RUN)
    elif op == "alloff":
        data = proto.pack_cmd(seq, 0, proto.CMD_ALL_OFF)
    elif op == "fallback":
        mode = proto.FALLBACK_BLANKET if args[1] == "blanket" else proto.FALLBACK_STOP
        data = proto.pack_cmd(seq, 0, proto.CMD_SET_FALLBACK, mode)
    elif op == "hb":
        data = proto.pack_hb(seq, 0, time.monotonic_ns(), int(time.monotonic() * 30))
    elif op == "det":
        n, e = float(args[1]), float(args[2])
        r = float(args[3]) if len(args) > 3 else 0.08
        data = proto.pack_det(seq, 0, 0, 0, [proto.Detection(n, e, r, 0.9, seq)])
    elif op == "bad":
        data = b"SPOT" + bytes(20)
    else:
        print(__doc__)
        sys.exit(1)
    socket.socket(socket.AF_INET, socket.SOCK_DGRAM).sendto(data, guest)
    print(f"sent {op} ({len(data)} bytes) to {guest[0]}:{guest[1]}")


if __name__ == "__main__":
    main()
