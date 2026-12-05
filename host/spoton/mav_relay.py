"""MAVLink relay between the PX4 GCS link and the QNX guest.

PX4 SITL sends its GCS link from 127.0.0.1:18570 to 127.0.0.1:14550 from start-up.
This relay binds :14550 and
  * copies every PX4 datagram to the guest (bridge.tel_rx) and to two local tees
    (recorder and perception), and
  * sends every datagram from anyone else (guest, tees) back to PX4 from the same
    socket, so PX4 keeps talking to the address it already knows.

The relay never parses MAVLink: the QNX side does that, as it would when wired
straight to a flight controller.

Fault injection (affects only the copies sent to the guest):
  --drop-to-guest-at S --drop-ms MS   one outage, S seconds after the first PX4 datagram
  --delay-ms MS                       constant extra delay
  control port (default 127.0.0.1:14599): send b"drop <ms>" or b"delay <ms>" at run time
These times are counted on the host's raw clock (hostclock.py), like everything else
the test bed measures.

Usage: python -m spoton.mav_relay [--guest-ip IP]
"""

from __future__ import annotations

import argparse
import collections
import select
import socket

from .config import load_config
from .hostclock import steady_ns

CONTROL_PORT = 14599


def run(args: argparse.Namespace) -> None:
    cfg = load_config(args.config)
    net = cfg["network"]
    guest = (args.guest_ip or net["guest_ip"], args.guest_port or int(net["guest_mav_port"]))
    tees = [("127.0.0.1", int(net["tee_recorder_port"])),
            ("127.0.0.1", int(net["tee_perception_port"]))]
    px4_port = int(net["px4_gcs_local_port"])
    px4_addr = ("127.0.0.1", px4_port)

    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind(("0.0.0.0", int(net["relay_port"])))
    ctl = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    ctl.bind(("127.0.0.1", args.control_port))

    delay_s = args.delay_ms / 1000.0
    drop_until = 0.0
    scheduled_drop = args.drop_to_guest_at
    delayed: collections.deque[tuple[float, bytes]] = collections.deque()
    t_first = 0.0
    n_px4 = n_back = n_dropped = 0
    t_report = steady_ns() / 1e9
    print(f"mav_relay: :{net['relay_port']} <-> px4 127.0.0.1:{px4_port}, guest {guest[0]}:"
          f"{guest[1]}, tees {tees[0][1]}/{tees[1][1]}", flush=True)

    while True:
        timeout = 0.5
        now = steady_ns() / 1e9
        if delayed:
            timeout = max(0.0, min(timeout, delayed[0][0] - now))
        ready, _, _ = select.select([sock, ctl], [], [], timeout)
        now = steady_ns() / 1e9

        while delayed and delayed[0][0] <= now:
            sock.sendto(delayed.popleft()[1], guest)

        if ctl in ready:
            words = ctl.recv(256).decode("ascii", "replace").split()
            if len(words) == 2 and words[0] == "drop":
                drop_until = now + float(words[1]) / 1000.0
                print(f"mav_relay: dropping guest telemetry for {words[1]} ms", flush=True)
            elif len(words) == 2 and words[0] == "delay":
                delay_s = float(words[1]) / 1000.0
                print(f"mav_relay: guest delay {words[1]} ms", flush=True)

        if sock in ready:
            try:
                data, src = sock.recvfrom(65535)
            except ConnectionError:
                continue  # ICMP port unreachable from a tee that is not running yet
            if src[0] == "127.0.0.1" and src[1] == px4_port:
                px4_addr = src
                n_px4 += 1
                if t_first == 0.0:
                    t_first = now
                if scheduled_drop is not None and now - t_first >= scheduled_drop:
                    drop_until = now + args.drop_ms / 1000.0
                    scheduled_drop = None
                    print(f"mav_relay: dropping guest telemetry for {args.drop_ms} ms",
                          flush=True)
                for tee in tees:
                    try:
                        sock.sendto(data, tee)
                    except OSError:
                        pass
                if now < drop_until:
                    n_dropped += 1
                elif delay_s > 0.0:
                    delayed.append((now + delay_s, data))
                else:
                    try:
                        sock.sendto(data, guest)
                    except OSError:
                        pass  # guest not reachable (yet)
            else:
                n_back += 1
                try:
                    sock.sendto(data, px4_addr)
                except OSError:
                    pass

        if args.verbose and now - t_report >= 5.0:
            print(f"mav_relay: px4->out {n_px4} datagrams, back->px4 {n_back}, "
                  f"dropped {n_dropped}", flush=True)
            t_report = now


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--config", default=None)
    ap.add_argument("--guest-ip", default=None, help="override network.guest_ip")
    ap.add_argument("--guest-port", type=int, default=None, help="override network.guest_mav_port")
    ap.add_argument("--drop-to-guest-at", type=float, default=None, metavar="S")
    ap.add_argument("--drop-ms", type=float, default=300.0)
    ap.add_argument("--delay-ms", type=float, default=0.0)
    ap.add_argument("--control-port", type=int, default=CONTROL_PORT)
    ap.add_argument("-v", "--verbose", action="store_true")
    try:
        run(ap.parse_args())
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
