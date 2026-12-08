"""Offboard lawnmower mission over the field, with a speed profile per lane.

Flies each lane as a straight pass: position carrot plus velocity feed-forward at
mission.setpoint_hz, yaw along the lane. Profiles (mission.profiles):
  const  constant speed
  step   v1 until at_frac of the field length, then v2
  ramp   linear from v1 to v2 over the field length
  stop   (sorter scene only) v, a halt of hold_s seconds at at_frac, then v again

The mission also tells the QNX scheduler when the run starts and stops (SPOT CMD),
and can run shell commands at a chosen point of a lane (fault injection hooks).

In the sorter scene (config scene.name sorter) there is nothing to fly: the mission
starts the belt simulator's profile (spoton.beltsim) and follows its progress over
the one lane, 0, for the hooks.

Usage: python -m spoton.mission --profile const5 [--hook LANE:FRAC:COMMAND ...]
"""

from __future__ import annotations

import argparse
import asyncio
import math
import socket
import subprocess
import time
import warnings
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from . import proto
from .config import lane_centers_e_m, load_config, scene_name

with warnings.catch_warnings():
    warnings.simplefilter("ignore", FutureWarning)  # mavsdk<4 rename notice; pinned on purpose
    from mavsdk import System
    from mavsdk.offboard import OffboardError, PositionNedYaw, VelocityNedYaw

ACCEL_MPS2 = 3.0       # reference acceleration and braking
TRANSIT_SPEED_MPS = 3.0
RUN_OUT_M = 10.0       # braking room after the field


@dataclass(frozen=True)
class Lane:
    index: int
    e_m: float
    n_from: float
    n_to: float

    @property
    def direction(self) -> int:
        return 1 if self.n_to > self.n_from else -1

    @property
    def yaw_deg(self) -> float:
        return 0.0 if self.direction > 0 else 180.0


def plan_lanes(cfg: dict[str, Any]) -> list[Lane]:
    n0, n1 = (float(v) for v in cfg["field"]["n_range_m"])
    run_in = float(cfg["mission"]["run_in_m"])
    lanes = []
    for i, e in enumerate(lane_centers_e_m(cfg)):
        if i % 2 == 0:
            lanes.append(Lane(i, e, n0 - run_in, n1 + RUN_OUT_M))
        else:
            lanes.append(Lane(i, e, n1 + run_in, n0 - RUN_OUT_M))
    return lanes


def field_fraction(cfg: dict[str, Any], lane: Lane, n: float) -> float:
    """Progress through the field along the lane: 0 at entry, 1 at exit."""
    n0, n1 = (float(v) for v in cfg["field"]["n_range_m"])
    return (n - n0) / (n1 - n0) if lane.direction > 0 else (n1 - n) / (n1 - n0)


def profile_speed(profile: dict[str, Any], frac: float) -> float:
    kind = profile["type"]
    if kind == "const":
        return float(profile["v"])
    v1, v2 = float(profile["v1"]), float(profile["v2"])
    if kind == "step":
        return v1 if frac < float(profile.get("at_frac", 0.5)) else v2
    if kind == "ramp":
        return v1 + (v2 - v1) * min(1.0, max(0.0, frac))
    raise ValueError(f"unknown profile type: {kind}")


class Hooks:
    """Shell commands to run when a lane reaches a fraction of the field."""

    def __init__(self, specs: list[str]) -> None:
        self.pending: list[tuple[int, float, str]] = []
        for spec in specs:
            lane, frac, cmd = spec.split(":", 2)
            self.pending.append((int(lane), float(frac), cmd))

    def check(self, lane: int, frac: float, log: Any) -> None:
        for hook in list(self.pending):
            if hook[0] == lane and frac >= hook[1]:
                self.pending.remove(hook)
                log(f"hook lane {lane} frac {hook[1]}: {hook[2]}")
                subprocess.Popen(hook[2], shell=True)


class RunControl:
    """What both scenes' missions do: SPOT commands to the guest, hooks, mission.csv."""

    def __init__(self, args: argparse.Namespace) -> None:
        self.cfg = load_config(args.config)
        self.args = args
        self.profile = self.cfg["mission"]["profiles"][args.profile]
        self.hooks = Hooks(args.hook)
        net = self.cfg["network"]
        self.guest = (args.guest_ip or net["guest_ip"], int(net["guest_spot_port"]))
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.seq = 0
        self.t0 = time.monotonic()
        self.events = None
        if args.run_dir:
            self.events = open(Path(args.run_dir) / "mission.csv", "w", encoding="utf-8")
            self.events.write("t_s,event\n")

    def log(self, text: str) -> None:
        t = time.monotonic() - self.t0
        print(f"mission [{t:6.1f}s] {text}", flush=True)
        if self.events:
            self.events.write(f"{t:.3f},{text}\n")
            self.events.flush()

    def send_cmd(self, op: int, arg16: int = 0, arg32: int = 0) -> None:
        self.seq += 1
        try:
            self.sock.sendto(proto.pack_cmd(self.seq, self.args.run_id, op, arg16, arg32),
                             self.guest)
        except OSError as e:
            self.log(f"could not send SPOT command: {e}")

    def fallback(self) -> int:
        chosen = self.args.fallback or self.cfg["planner"]["fallback"]
        return proto.FALLBACK_BLANKET if chosen == "blanket" else proto.FALLBACK_STOP


class BeltMission(RunControl):
    """The sorter scene: start the belt simulator's profile and follow it to its end."""

    REPORT_TIMEOUT_S = 5.0

    def run(self) -> None:
        belt = ("127.0.0.1", int(self.cfg["belt"]["control_port"]))
        ctl = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        ctl.bind(("127.0.0.1", 0))
        ctl.settimeout(0.5)
        self.send_cmd(proto.CMD_SET_FALLBACK, arg16=self.fallback())
        self.send_cmd(proto.CMD_START_RUN, arg32=self.args.run_id)
        self.log(f"START_RUN {self.args.run_id}")
        time.sleep(0.3)
        self.log(f"lane 0 start: belt profile {self.args.profile}")
        ctl.sendto(b"go", belt)
        started = False
        t_heard = time.monotonic()
        while True:
            try:
                data, _ = ctl.recvfrom(256)
            except (TimeoutError, ConnectionError):
                if time.monotonic() - t_heard > self.REPORT_TIMEOUT_S:
                    raise RuntimeError("the belt simulator does not answer") from None
                if not started:
                    ctl.sendto(b"go", belt)     # it may not have been listening yet
                continue
            t_heard = time.monotonic()
            started = True
            words = data.decode("ascii", "replace").split()
            if words and words[0] == "done":
                break
            if len(words) == 4 and words[0] == "pos":
                self.hooks.check(0, float(words[3]), self.log)
        self.log("lane 0 end: belt stopped")
        time.sleep(1.0)
        self.send_cmd(proto.CMD_STOP_RUN)
        self.log("STOP_RUN")


class Mission(RunControl):
    def __init__(self, args: argparse.Namespace) -> None:
        super().__init__(args)
        self.alt = float(self.cfg["mission"]["alt_m"])
        self.dt = 1.0 / float(self.cfg["mission"]["setpoint_hz"])
        self.drone = System()
        self.pos = (0.0, 0.0, 0.0)
        self.vel = (0.0, 0.0)

    async def track_position(self) -> None:
        async for pv in self.drone.telemetry.position_velocity_ned():
            self.pos = (pv.position.north_m, pv.position.east_m, pv.position.down_m)
            self.vel = (pv.velocity.north_m_s, pv.velocity.east_m_s)

    async def goto(self, n: float, e: float, yaw_deg: float) -> None:
        """Straight transit to a point at TRANSIT_SPEED, then wait until settled."""
        n_start, e_start = self.pos[0], self.pos[1]
        dist = math.hypot(n - n_start, e - e_start)
        s = v = 0.0
        loop = asyncio.get_running_loop()
        t_next = loop.time()
        while dist > 0.05 and s < dist:
            v_goal = min(TRANSIT_SPEED_MPS, math.sqrt(2.0 * ACCEL_MPS2 * max(0.0, dist - s)) + 0.05)
            v += max(-ACCEL_MPS2 * self.dt, min(ACCEL_MPS2 * self.dt, v_goal - v))
            s = min(dist, s + v * self.dt)
            a = s / dist
            un, ue = (n - n_start) / dist, (e - e_start) / dist
            await self.drone.offboard.set_position_velocity_ned(
                PositionNedYaw(n_start + a * (n - n_start), e_start + a * (e - e_start),
                               -self.alt, yaw_deg),
                VelocityNedYaw(un * v, ue * v, 0.0, yaw_deg))
            t_next += self.dt
            await asyncio.sleep(max(0.0, t_next - loop.time()))
        deadline = loop.time() + 15.0
        while loop.time() < deadline:
            await self.drone.offboard.set_position_ned(PositionNedYaw(n, e, -self.alt, yaw_deg))
            if (math.hypot(self.pos[0] - n, self.pos[1] - e) < 0.3
                    and math.hypot(*self.vel) < 0.2):
                break
            await asyncio.sleep(self.dt)
        await asyncio.sleep(1.0)  # let the yaw settle

    async def fly_lane(self, lane: Lane) -> None:
        length = abs(lane.n_to - lane.n_from)
        d = lane.direction
        s = v = 0.0
        loop = asyncio.get_running_loop()
        t_next = loop.time()
        self.log(f"lane {lane.index} start e={lane.e_m:+.1f} "
                 f"{'north' if d > 0 else 'south'}bound")
        while s < length - 0.02:
            n = lane.n_from + d * s
            frac = field_fraction(self.cfg, lane, n)
            v_goal = min(profile_speed(self.profile, frac),
                         math.sqrt(2.0 * ACCEL_MPS2 * max(0.0, length - s)) + 0.05)
            v += max(-ACCEL_MPS2 * self.dt, min(ACCEL_MPS2 * self.dt, v_goal - v))
            s = min(length, s + v * self.dt)
            await self.drone.offboard.set_position_velocity_ned(
                PositionNedYaw(lane.n_from + d * s, lane.e_m, -self.alt, lane.yaw_deg),
                VelocityNedYaw(d * v, 0.0, 0.0, lane.yaw_deg))
            # hooks fire on the vehicle's real progress, not on the reference
            self.hooks.check(lane.index, field_fraction(self.cfg, lane, self.pos[0]), self.log)
            t_next += self.dt
            await asyncio.sleep(max(0.0, t_next - loop.time()))
        self.log(f"lane {lane.index} end")

    async def run(self) -> None:
        drone = self.drone
        await drone.connect(system_address=self.cfg["network"]["mavsdk_url"])
        async for state in drone.core.connection_state():
            if state.is_connected:
                break
        async for health in drone.telemetry.health():
            if health.is_global_position_ok and health.is_home_position_ok and health.is_armable:
                break
        self.log("PX4 connected and healthy")
        tracker = asyncio.ensure_future(self.track_position())
        lanes = plan_lanes(self.cfg)[: self.args.lanes or None]

        await drone.action.set_takeoff_altitude(self.alt)
        await drone.action.arm()
        await drone.action.takeoff()
        while -self.pos[2] < self.alt - 0.3:
            await asyncio.sleep(0.1)
        self.log(f"airborne at {-self.pos[2]:.1f} m")
        await asyncio.sleep(3.0)  # hover: the recorder compares truth and estimate here

        await drone.offboard.set_position_ned(
            PositionNedYaw(self.pos[0], self.pos[1], -self.alt, lanes[0].yaw_deg))
        try:
            await drone.offboard.start()
        except OffboardError as e:
            self.log(f"offboard start failed: {e._result.result}")
            await drone.action.land()
            raise

        fallback = self.fallback()
        for i, lane in enumerate(lanes):
            await self.goto(lane.n_from, lane.e_m, lane.yaw_deg)
            if i == 0:
                self.send_cmd(proto.CMD_SET_FALLBACK, arg16=fallback)
                self.send_cmd(proto.CMD_START_RUN, arg32=self.args.run_id)
                self.log(f"START_RUN {self.args.run_id}")
                await asyncio.sleep(0.3)
            await self.fly_lane(lane)
        await asyncio.sleep(1.0)
        self.send_cmd(proto.CMD_STOP_RUN)
        self.log("STOP_RUN")

        await drone.offboard.stop()
        await drone.action.land()
        self.log("landing")
        async for armed in drone.telemetry.armed():
            if not armed:
                break
        self.log("landed and disarmed")
        tracker.cancel()


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--config", default=None)
    ap.add_argument("--profile", default=None, help="mission.profiles key (default run.profile)")
    ap.add_argument("--guest-ip", default=None)
    ap.add_argument("--run-id", type=int, default=1)
    ap.add_argument("--run-dir", default=None, help="write mission.csv here")
    ap.add_argument("--lanes", type=int, default=0, help="fly only the first N lanes")
    ap.add_argument("--fallback", choices=("stop", "blanket"), default=None)
    ap.add_argument("--hook", action="append", default=[], metavar="LANE:FRAC:COMMAND",
                    help="run a shell command when a lane reaches a fraction of the field")
    args = ap.parse_args()
    cfg = load_config(args.config)
    if args.profile is None:
        args.profile = cfg["run"]["profile"]
    if scene_name(cfg) == "sorter":
        BeltMission(args).run()
    else:
        asyncio.run(Mission(args).run())


if __name__ == "__main__":
    main()
