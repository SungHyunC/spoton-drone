"""Conveyor belt simulator for the sorter scene. It stands in for PX4.

The ejector bar is fixed over a moving belt. In the belt's own frame the items lie
still and the bar travels along the belt, so the belt is flown like one lane of a
field: north is the distance along the belt, east the position across it. This
process talks to the rest of SpotOn as the PX4 GCS link does, on the same ports and
with the same MAVLink messages, so the relay, the QNX bridge and scheduler,
perception and the recorder run unchanged:

  LOCAL_POSITION_NED   the belt encoder's reading: what the scheduler plans with
  ATTITUDE             yaw 0: the bar always moves along +north
  TIMESYNC             the simulator's clock, stamped as the message leaves
  HEARTBEAT            as the autopilot (system 1, component 1)
  ODOMETRY             the belt's exact state, the ground truth (MAV_ESTIMATOR_TYPE_MOCAP);
                       HIL_STATE_QUATERNION carries latitude and longitude in steps of
                       about 1 cm, too coarse for items a few centimetres across
  GPS_GLOBAL_ORIGIN    when asked (nothing in this scene needs it; it is answered anyway)

Rates are those of px4.rates_hz (ODOMETRY at the HIL_STATE_QUATERNION rate). Every
sample is taken on a whole millisecond of the simulator's clock, which runs on the
host's CLOCK_MONOTONIC_RAW (hostclock.py) from the moment this process starts.

The belt stands still until the mission sends "go" to belt.control_port. It then runs
the speed profile (mission.profiles, by the fraction of the belt that has passed the
ejector line), reports "pos <s> <v> <frac>" ten times a second to whoever sent "go",
brakes after the last item has passed, and says "done".

Usage: python -m spoton.beltsim --profile const2 [--config config/sorter.yaml]
"""

from __future__ import annotations

import argparse
import collections
import math
import select
import signal
import socket
from typing import Any

from pymavlink.dialects.v20 import common as mav

from .config import load_config, scene_name
from .hostclock import steady_ns
from .mission import profile_speed

ORIGIN = (47.397742, 8.545594, 488.0)   # lat, lon (deg), alt (m): any fixed place will do
SUBSTEP_S = 0.001
REPORT_S = 0.1
NAN_COV = [float("nan")] + [0.0] * 20


class Belt:
    """Belt travel s (the ejector line's position in the belt frame) and speed v, driven
    towards the profile's speed with the drive's acceleration limit."""

    def __init__(self, cfg: dict[str, Any], profile: dict[str, Any]) -> None:
        n0, n1 = (float(v) for v in cfg["field"]["n_range_m"])
        bc = cfg["belt"]
        self.n0, self.n1 = n0, n1
        self.accel = float(bc["accel_mps2"])
        self.profile = profile
        self.s = n0 - float(bc["run_in_m"])
        self.s_end = n1 + float(bc["run_out_m"])
        self.v = 0.0
        self.t = 0.0
        self.running = False
        self.finished = False
        self.hold_until: float | None = None   # stop profile: when the halt ends
        self.halted = False                    # stop profile: the halt is over

    @property
    def frac(self) -> float:
        return (self.s - self.n0) / (self.n1 - self.n0)

    def target_speed(self) -> float:
        if not self.running or self.s >= self.s_end:
            return 0.0
        p = self.profile
        if p["type"] != "stop":
            return profile_speed(p, self.frac)
        if self.halted or self.frac < float(p["at_frac"]):
            return float(p["v"])
        if self.hold_until is None:
            if self.v > 0.0:
                return 0.0                     # braking
            self.hold_until = self.t + float(p["hold_s"])
        if self.t < self.hold_until:
            return 0.0                         # standing still
        self.halted = True
        return float(p["v"])

    def advance(self, dt: float) -> None:
        """Move on by dt seconds, in steps of at most 1 ms (the profile follows the belt)."""
        while dt > 1e-12:
            h = min(dt, SUBSTEP_S)
            vt = self.target_speed()
            dv = vt - self.v
            t_acc = min(h, abs(dv) / self.accel)
            sgn = 1.0 if dv >= 0.0 else -1.0
            self.s += self.v * t_acc + 0.5 * sgn * self.accel * t_acc * t_acc
            self.v = vt if t_acc < h else max(0.0, self.v + sgn * self.accel * t_acc)
            self.s += self.v * (h - t_acc)
            self.t += h
            dt -= h
        if self.running and self.s >= self.s_end and self.v == 0.0:
            self.finished = True


class Encoder:
    """The belt encoder: travel in counts of res_m, speed from the count over a window."""

    def __init__(self, res_m: float, window_s: float) -> None:
        self.res = res_m
        self.window_ms = max(1, int(round(window_s * 1000.0)))
        self.hist: collections.deque[tuple[int, float]] = collections.deque()

    def read(self, t_ms: int, s: float) -> tuple[float, float]:
        pos = math.floor(s / self.res) * self.res
        self.hist.append((t_ms, pos))
        # Keep the newest reading at or before the window's start: a read that comes late
        # (this loop was not scheduled for longer than the window) still gets a speed over
        # the last window or more, never a zero from a single reading.
        while len(self.hist) > 1 and self.hist[1][0] <= t_ms - self.window_ms:
            self.hist.popleft()
        t0, p0 = self.hist[0]
        v = (pos - p0) / ((t_ms - t0) / 1000.0) if t_ms > t0 else 0.0
        return pos, v


class BeltLink:
    """The MAVLink side: what PX4's GCS link would send, from the same port."""

    def __init__(self, cfg: dict[str, Any]) -> None:
        net = cfg["network"]
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.sock.bind(("127.0.0.1", int(net["px4_gcs_local_port"])))
        self.relay = ("127.0.0.1", int(net["relay_port"]))
        self.mav = mav.MAVLink(None, srcSystem=1, srcComponent=mav.MAV_COMP_ID_AUTOPILOT1)
        self.parser = mav.MAVLink(None)
        self.parser.robust_parsing = True
        rates = cfg["px4"]["rates_hz"]
        self.period_ms = {
            "LOCAL_POSITION_NED": 1000.0 / float(rates["LOCAL_POSITION_NED"]),
            "ATTITUDE": 1000.0 / float(rates["ATTITUDE"]),
            "TIMESYNC": 1000.0 / float(rates["TIMESYNC"]),
            "ODOMETRY": 1000.0 / float(rates.get("HIL_STATE_QUATERNION", 50.0)),
            "HEARTBEAT": 1000.0,
        }
        self.next_ms = dict.fromkeys(self.period_ms, 0.0)
        self.sent: collections.Counter[str] = collections.Counter()

    def send(self, msg: Any) -> None:
        try:
            self.sock.sendto(msg.pack(self.mav), self.relay)
            self.sent[msg.get_type()] += 1
        except OSError:
            pass  # relay not up yet

    def due(self, t_ms: int) -> list[str]:
        out = []
        for name, period in self.period_ms.items():
            if t_ms >= self.next_ms[name]:
                out.append(name)
                self.next_ms[name] += period
                if self.next_ms[name] <= t_ms:      # fell behind: start the rhythm again
                    self.next_ms[name] = t_ms + period
        return out

    def origin(self) -> Any:
        lat, lon, alt = ORIGIN
        return self.mav.gps_global_origin_encode(int(round(lat * 1e7)), int(round(lon * 1e7)),
                                                 int(round(alt * 1000.0)))

    def poll_requests(self) -> None:
        """Answer requests for GPS_GLOBAL_ORIGIN; everything else (rate requests,
        heartbeats of the other side) needs no answer."""
        while True:
            try:
                data = self.sock.recv(65535, socket.MSG_DONTWAIT)
            except (BlockingIOError, ConnectionError):
                return
            try:
                msgs = self.parser.parse_buffer(data) or []
            except mav.MAVError:
                continue
            for m in msgs:
                if (m.get_type() == "COMMAND_LONG" and m.command == mav.MAV_CMD_REQUEST_MESSAGE
                        and int(m.param1) == mav.MAVLINK_MSG_ID_GPS_GLOBAL_ORIGIN):
                    self.send(self.origin())


def run(args: argparse.Namespace) -> None:
    cfg = load_config(args.config)
    if scene_name(cfg) != "sorter":
        raise SystemExit("beltsim: this configuration is not the sorter scene "
                         "(use --config config/sorter.yaml or SPOTON_CONFIG)")
    profiles = cfg["mission"]["profiles"]
    if args.profile not in profiles:
        raise SystemExit(f"beltsim: unknown profile '{args.profile}', choose from "
                         f"{', '.join(profiles)}")
    bc = cfg["belt"]
    belt = Belt(cfg, profiles[args.profile])
    enc = Encoder(float(bc["encoder_m"]), float(bc["encoder_window_s"]))
    link = BeltLink(cfg)
    ctl = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    ctl.bind(("127.0.0.1", int(bc["control_port"])))
    mission: tuple[str, int] | None = None
    stop = False

    def on_signal(_sig: int, _frame: Any) -> None:
        nonlocal stop
        stop = True

    signal.signal(signal.SIGTERM, on_signal)
    signal.signal(signal.SIGINT, on_signal)

    boot_ns = steady_ns()
    t_ms = 0
    late = {"over_2ms": 0, "over_10ms": 0, "max_ms": 0}
    pos, v_est = enc.read(0, belt.s)
    next_report = next_print = 0.0
    done_sent = 0
    print(f"beltsim: profile {args.profile} {belt.profile}, belt {belt.n0:g}..{belt.n1:g} m, "
          f"start at s={belt.s:.2f} m; MAVLink :{link.sock.getsockname()[1]} -> relay "
          f":{link.relay[1]}, control :{ctl.getsockname()[1]}", flush=True)

    while not stop:
        now_ms = (steady_ns() - boot_ns) // 1_000_000
        if now_ms > t_ms:
            gap = now_ms - t_ms
            if gap > 2:
                # this loop was not scheduled for a while: count it (a test bed property)
                late["over_2ms"] += 1
                late["over_10ms"] += gap > 10
                late["max_ms"] = max(late["max_ms"], gap)
            belt.advance(gap / 1000.0)
            t_ms = now_ms
            pos, v_est = enc.read(t_ms, belt.s)
            for name in link.due(t_ms):
                if name == "LOCAL_POSITION_NED":
                    link.send(link.mav.local_position_ned_encode(t_ms, pos, 0.0, 0.0, v_est,
                                                                 0.0, 0.0))
                elif name == "ATTITUDE":
                    link.send(link.mav.attitude_encode(t_ms, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0))
                elif name == "ODOMETRY":
                    link.send(link.mav.odometry_encode(
                        t_ms * 1000, mav.MAV_FRAME_LOCAL_NED, mav.MAV_FRAME_LOCAL_NED,
                        belt.s, 0.0, 0.0, [1.0, 0.0, 0.0, 0.0], belt.v, 0.0, 0.0, 0.0, 0.0, 0.0,
                        NAN_COV, NAN_COV, 0, mav.MAV_ESTIMATOR_TYPE_MOCAP, 100))
                elif name == "TIMESYNC":
                    # stamped as it leaves, as PX4 does (the clocks are aligned with this one)
                    link.send(link.mav.timesync_encode(0, steady_ns() - boot_ns))
                elif name == "HEARTBEAT":
                    link.send(link.mav.heartbeat_encode(mav.MAV_TYPE_GENERIC,
                                                        mav.MAV_AUTOPILOT_GENERIC, 0, 0,
                                                        mav.MAV_STATE_ACTIVE))

        link.poll_requests()
        while True:
            try:
                data, src = ctl.recvfrom(256, socket.MSG_DONTWAIT)
            except (BlockingIOError, ConnectionError):
                break
            if data.strip() == b"go" and not belt.running:
                belt.running = True
                mission = src
                print(f"beltsim [{t_ms / 1000:7.2f}s] go", flush=True)

        t_s = t_ms / 1000.0
        if mission is not None and t_s >= next_report:
            next_report = t_s + REPORT_S
            msg = (b"done" if belt.finished
                   else f"pos {belt.s:.4f} {belt.v:.3f} {belt.frac:.4f}".encode())
            if belt.finished:
                done_sent += 1
            if done_sent <= 10:
                try:
                    ctl.sendto(msg, mission)
                except OSError:
                    pass
        if t_s >= next_print:
            next_print = t_s + 1.0
            state = ("done" if belt.finished else "running" if belt.running else "waiting")
            print(f"beltsim [{t_s:7.2f}s] {state} s={belt.s:7.3f} m v={belt.v:5.2f} m/s "
                  f"frac={belt.frac:+.3f}", flush=True)

        wait = max(0.0, ((t_ms + 1) * 1_000_000 - (steady_ns() - boot_ns)) / 1e9)
        try:
            select.select([link.sock, ctl], [], [], wait)
        except InterruptedError:
            pass
    print(f"beltsim: stopped at s={belt.s:.3f} m, sent {dict(link.sent)}, "
          f"late steps {late}", flush=True)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--config", default=None)
    ap.add_argument("--profile", default=None, help="mission.profiles key (default run.profile)")
    args = ap.parse_args()
    if args.profile is None:
        args.profile = load_config(args.config)["run"]["profile"]
    run(args)


if __name__ == "__main__":
    main()
