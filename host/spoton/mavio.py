"""Host-side MAVLink helpers for the relay tees (recorder and perception).

A tee socket receives raw PX4 datagrams from mav_relay. Anything sent from the
same socket to the relay port is forwarded to PX4, which is how the recorder
requests message rates.
"""

from __future__ import annotations

import collections
import math
import socket
from dataclasses import dataclass

from pymavlink.dialects.v20 import common as mav

from .hostclock import steady_ns
from .traj import latlon_to_ne, quat_to_yaw

ORIGIN_REQUEST_NS = 1_000_000_000   # ask for the estimator's origin this often until it is known

MSG_ID = {
    "ATTITUDE": mav.MAVLINK_MSG_ID_ATTITUDE,
    "LOCAL_POSITION_NED": mav.MAVLINK_MSG_ID_LOCAL_POSITION_NED,
    "HIL_STATE_QUATERNION": mav.MAVLINK_MSG_ID_HIL_STATE_QUATERNION,
    "GPS_GLOBAL_ORIGIN": mav.MAVLINK_MSG_ID_GPS_GLOBAL_ORIGIN,
    "TIMESYNC": mav.MAVLINK_MSG_ID_TIMESYNC,
}


def truth_stream(cfg: dict) -> str:
    """The ground-truth stream of the configured scene (scene.truth)."""
    return str((cfg.get("scene") or {}).get("truth", "hil_state"))


@dataclass(frozen=True)
class Sample:
    t_us: int
    n: float
    e: float
    d: float
    vn: float
    ve: float
    vd: float
    yaw: float

    def row(self) -> tuple:
        return (self.t_us, round(self.n, 4), round(self.e, 4), round(self.d, 4),
                round(self.vn, 4), round(self.ve, 4), round(self.vd, 4), round(self.yaw, 5))

    def extrapolate(self, t_us: int) -> Sample:
        dt = (t_us - self.t_us) / 1e6
        return Sample(t_us, self.n + self.vn * dt, self.e + self.ve * dt, self.d + self.vd * dt,
                      self.vn, self.ve, self.vd, self.yaw)


class TeeLink:
    """One relay tee: parses PX4 messages and tracks the estimated and true pose.

    The true pose arrives as latitude and longitude. It is put into the local frame of
    the estimate with the estimator's own origin, GPS_GLOBAL_ORIGIN, which PX4 sends
    when it changes and when asked: this asks until it has it. Every process that
    listens therefore works in the same frame, to the last digit. HOME_POSITION is not
    used for this. PX4 takes its first home from a raw GPS fix before the estimator
    has an origin, so an origin worked back from it is off by the GPS error of that
    moment (centimetres), and a process that starts a little later sees another home.

    truth="odometry" (the sorter scene, config scene.truth) takes the true pose instead
    from ODOMETRY messages of estimator type MOCAP in the local NED frame, which the belt
    simulator sends with float coordinates; HIL_STATE_QUATERNION is then ignored. The
    estimate and the truth are in one frame by construction there.
    """

    def __init__(self, port: int, relay_port: int, sysid: int = 255, compid: int = 190,
                 truth: str = "hil_state") -> None:
        if truth not in ("hil_state", "odometry"):
            raise ValueError(f"unknown ground-truth stream: {truth}")
        self.truth_kind = truth
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.sock.bind(("127.0.0.1", port))
        self.relay = ("127.0.0.1", relay_port)
        self.parser = mav.MAVLink(None, srcSystem=sysid, srcComponent=compid)
        self.parser.robust_parsing = True
        self.target_system = 1
        self.yaw = 0.0
        self.have_yaw = False
        self.est: Sample | None = None
        self.truth: Sample | None = None
        self.origin: tuple[float, float, float] | None = None  # lat, lon (deg), alt (m)
        self.origin_source = ""
        self.origin_changes = 0  # PX4 reported another origin later (the first one is kept)
        self._origin_last: tuple[float, float] | None = None
        self._origin_req_ns = 0
        self.est_hist: collections.deque[Sample] = collections.deque(maxlen=400)
        self._truth_raw: list[tuple] = []  # truth samples that arrived before the origin
        self.counts: collections.Counter[str] = collections.Counter()
        # (host ns at receive on the steady clock, PX4 time us, sent) pairs, drained by the
        # recorder so the evaluator can map clocks without trusting the scheduler's own
        # estimate. sent = 1: PX4 wrote the stamp as it sent the message (TIMESYNC).
        # sent = 0: the stamp of the true state in the message, which can be one
        # simulation step old by the time the message leaves.
        self.clock_pairs: list[tuple[int, int, int]] = []

    def fileno(self) -> int:
        return self.sock.fileno()

    def request_rate(self, name: str, hz: float) -> None:
        interval_us = 1e6 / hz if hz > 0 else -1
        msg = self.parser.command_long_encode(
            self.target_system, 1, mav.MAV_CMD_SET_MESSAGE_INTERVAL, 0,
            MSG_ID[name], interval_us, 0, 0, 0, 0, 0)
        self.sock.sendto(msg.pack(self.parser), self.relay)

    def request_message(self, name: str) -> None:
        """Ask PX4 to send one message now (MAV_CMD_REQUEST_MESSAGE)."""
        msg = self.parser.command_long_encode(
            self.target_system, 1, mav.MAV_CMD_REQUEST_MESSAGE, 0,
            MSG_ID[name], 0, 0, 0, 0, 0, 0)
        self.sock.sendto(msg.pack(self.parser), self.relay)

    def _truth_sample(self, raw: tuple) -> Sample:
        t_us, lat, lon, alt, vn, ve, vd, yaw = raw
        assert self.origin is not None
        n, e = latlon_to_ne(lat, lon, self.origin[0], self.origin[1])
        return Sample(t_us, n, e, -(alt - self.origin[2]), vn, ve, vd, yaw)

    def poll(self) -> tuple[list[Sample], list[Sample]]:
        """Read everything pending. Returns new (estimated, true) samples."""
        new_est: list[Sample] = []
        new_truth: list[Sample] = []
        if self.origin is None and steady_ns() - self._origin_req_ns >= ORIGIN_REQUEST_NS:
            self._origin_req_ns = steady_ns()
            self.request_message("GPS_GLOBAL_ORIGIN")
        while True:
            try:
                data = self.sock.recv(65535, socket.MSG_DONTWAIT)
            except (BlockingIOError, ConnectionError):
                break
            rx_ns = steady_ns()
            try:
                msgs = self.parser.parse_buffer(data) or []
            except mav.MAVError:
                continue
            for m in msgs:
                kind = m.get_type()
                self.counts[kind] += 1
                if kind == "ATTITUDE":
                    self.yaw = m.yaw
                    self.have_yaw = True
                elif kind == "LOCAL_POSITION_NED":
                    s = Sample(m.time_boot_ms * 1000, m.x, m.y, m.z, m.vx, m.vy, m.vz, self.yaw)
                    self.est = s
                    self.est_hist.append(s)
                    new_est.append(s)
                elif kind == "ODOMETRY" and self.truth_kind == "odometry":
                    if (m.estimator_type != mav.MAV_ESTIMATOR_TYPE_MOCAP
                            or m.frame_id != mav.MAV_FRAME_LOCAL_NED):
                        continue
                    q = m.q
                    self.clock_pairs.append((rx_ns, m.time_usec, 0))
                    self.truth = Sample(m.time_usec, m.x, m.y, m.z, m.vx, m.vy, m.vz,
                                        quat_to_yaw(q[0], q[1], q[2], q[3]))
                    new_truth.append(self.truth)
                elif kind == "HIL_STATE_QUATERNION" and self.truth_kind == "hil_state":
                    q = m.attitude_quaternion
                    self.clock_pairs.append((rx_ns, m.time_usec, 0))
                    raw = (m.time_usec, m.lat / 1e7, m.lon / 1e7, m.alt / 1000.0,
                           m.vx / 100.0, m.vy / 100.0, m.vz / 100.0,
                           quat_to_yaw(q[0], q[1], q[2], q[3]))
                    if self.origin is None:
                        self._truth_raw.append(raw)
                    else:
                        self.truth = self._truth_sample(raw)
                        new_truth.append(self.truth)
                elif kind == "TIMESYNC":
                    # tc1 == 0: the autopilot's own stamp, not an answer to a request
                    if m.tc1 == 0 and m.ts1 > 0 and m.get_srcComponent() == 1:
                        self.clock_pairs.append((rx_ns, m.ts1 // 1000, 1))
                elif kind == "GPS_GLOBAL_ORIGIN":
                    where = (m.latitude / 1e7, m.longitude / 1e7)
                    if self.origin is None:
                        self.origin = (*where, m.altitude / 1000.0)
                        self.origin_source = kind
                        for raw in self._truth_raw:
                            self.truth = self._truth_sample(raw)
                            new_truth.append(self.truth)
                        self._truth_raw.clear()
                    elif where != self._origin_last:
                        self.origin_changes += 1  # the estimator moved its origin in flight
                    self._origin_last = where
                elif kind == "HEARTBEAT" and m.get_srcComponent() == 1:
                    self.target_system = m.get_srcSystem()
        return new_est, new_truth

    def est_at(self, t_us: int) -> Sample | None:
        """Estimated pose at a PX4 time: interpolated, or extrapolated from the newest."""
        hist = self.est_hist
        if not hist:
            return None
        if t_us >= hist[-1].t_us:
            return hist[-1].extrapolate(t_us)
        prev = hist[-1]
        for s in reversed(hist):
            if s.t_us <= t_us:
                span = prev.t_us - s.t_us
                a = (t_us - s.t_us) / span if span > 0 else 0.0
                dyaw = math.atan2(math.sin(prev.yaw - s.yaw), math.cos(prev.yaw - s.yaw))
                return Sample(t_us, s.n + a * (prev.n - s.n), s.e + a * (prev.e - s.e),
                              s.d + a * (prev.d - s.d), s.vn + a * (prev.vn - s.vn),
                              s.ve + a * (prev.ve - s.ve), s.vd + a * (prev.vd - s.vd),
                              s.yaw + a * dyaw)
            prev = s
        return hist[0]
