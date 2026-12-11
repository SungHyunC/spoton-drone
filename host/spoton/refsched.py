"""Reference scheduler: the planner and executor core running on the host.

This is a development and verification tool, NOT the product. The product's spray
scheduler, valve driver and bridge run on QNX 8.0 (qnx/). This module loads the
same C sources (plan.c, core.c built as tests/build/libspotplan.so) through ctypes
and speaks the same SPOT protocol, which gives:

  * an offline reference to compare the QNX edge log against (M2 gate), and
  * a stand-in for the guest while developing the host pipeline.

Results published in the README come from runs against the QNX guest only.

Usage: python -m spoton.refsched [--mav-port 14650]
"""

from __future__ import annotations

import argparse
import ctypes as C
import select
import socket
from pathlib import Path
from typing import Any

from pymavlink.dialects.v20 import common as mav

from . import proto
from .config import REPO_ROOT, load_config
from .guestconf import guest_conf
from .hostclock import steady_ns

LIB_PATH = REPO_ROOT / "tests" / "build" / "libspotplan.so"
BANKS, MAX_NOZZLES = 3, 8


class PlanCfg(C.Structure):
    _fields_ = [
        ("n_nozzles", C.c_int), ("max_windows_per_nozzle", C.c_int), ("mode", C.c_int * BANKS),
        ("spacing_m", C.c_double), ("band_m", C.c_double), ("x_boom_m", C.c_double),
        ("tick_s", C.c_double),
        ("lag_open_s", C.c_double), ("lag_close_s", C.c_double), ("drift_tau_s", C.c_double),
        ("margin_m", C.c_double), ("gap_merge_m", C.c_double),
        ("v_nom_mps", C.c_double), ("v_min_mps", C.c_double),
        ("min_on_s", C.c_double), ("min_off_s", C.c_double),
        ("heading_tol_deg", C.c_double), ("heading_drop_s", C.c_double),
        ("extrap_max_s", C.c_double), ("conf_min", C.c_double),
        ("accel_gain", C.c_double),
    ]


class CoreCfg(C.Structure):
    _fields_ = [
        ("plan", PlanCfg),
        ("tel_timeout_s", C.c_double), ("hb_timeout_s", C.c_double),
        ("frames_stall_s", C.c_double), ("tel_fresh_needed", C.c_int),
        ("v_max_mps", C.c_double), ("visible_ahead_m", C.c_double), ("fallback", C.c_int),
        ("blanket_bounded", C.c_int),
        ("blanket_n_min_m", C.c_double), ("blanket_n_max_m", C.c_double),
    ]


class PlanState(C.Structure):
    _fields_ = [("n_m", C.c_double), ("e_m", C.c_double), ("vn_mps", C.c_double),
                ("ve_mps", C.c_double), ("yaw_rad", C.c_double), ("t_sample_ns", C.c_int64),
                ("an_mps2", C.c_double), ("ae_mps2", C.c_double)]


class CoreTel(C.Structure):
    _fields_ = [("valid", C.c_int), ("seq", C.c_uint32), ("t_rx_ns", C.c_int64),
                ("state", PlanState)]


class PlanTag(C.Structure):
    _fields_ = [("window_id", C.c_uint32), ("planned_s_m", C.c_float), ("u_n", C.c_float),
                ("u_e", C.c_float)]


class PlanOut(C.Structure):
    _fields_ = [("mask", C.c_uint32), ("set_mask", C.c_uint32), ("clr_mask", C.c_uint32),
                ("cause", C.c_int), ("tag", PlanTag * MAX_NOZZLES)]


class SpotDet(C.Structure):
    _pack_ = 1
    _fields_ = [("n_m", C.c_float), ("e_m", C.c_float), ("radius_m", C.c_float),
                ("conf", C.c_float), ("det_id", C.c_uint32), ("cls", C.c_uint16),
                ("reserved", C.c_uint16)]


class SpotStatus(C.Structure):
    _pack_ = 1
    _fields_ = [
        ("qnx_ns", C.c_uint64), ("offset_ns", C.c_int64),
        ("ticks", C.c_uint32), ("overruns", C.c_uint32), ("tel_rx", C.c_uint32),
        ("det_rx", C.c_uint32), ("det_bad", C.c_uint32), ("det_dropped", C.c_uint32),
        ("windows_active", C.c_uint32), ("windows_late", C.c_uint32),
        ("windows_missed", C.c_uint32), ("boom_restarts", C.c_uint32),
        ("boom_down_ms", C.c_uint32),
        ("tel_age_ms", C.c_float), ("hb_age_ms", C.c_float), ("v_mps", C.c_float),
        ("lookahead_need_m", C.c_float),
        ("failsafe", C.c_uint8), ("fallback", C.c_uint8), ("advisory", C.c_uint8),
        ("out0", C.c_uint8),
    ]


def core_cfg_from_yaml(cfg: dict[str, Any], lib: C.CDLL) -> CoreCfg:
    """Build the executor configuration exactly as the QNX guest does: flatten the YAML
    into spoton.conf text (guestconf) and let qnx/spraysched/sched_conf.c map it."""
    cc = CoreCfg()
    err = C.create_string_buffer(128)
    text = guest_conf(cfg).encode("utf-8")
    if lib.sched_conf_from_text(text, C.byref(cc), err, C.c_size_t(len(err))) != 0:
        raise ValueError(f"spoton.conf: {err.value.decode()}")
    return cc


class ClockSync:
    """ctypes wrapper around qnx/common/clocksync.c (the QNX bridge uses the same code)."""

    SAMPLE, SENT = 0, 1   # CLOCKSYNC_SAMPLE, CLOCKSYNC_SENT

    def __init__(self, lib: C.CDLL, block_ns: int = 0) -> None:
        self.lib = lib
        lib.clocksync_sizeof.restype = C.c_size_t
        self.buf = C.create_string_buffer(int(lib.clocksync_sizeof()))
        lib.clocksync_init.argtypes = [C.c_void_p, C.c_int64]
        lib.clocksync_observe.argtypes = [C.c_void_p, C.c_int64, C.c_int64, C.c_int]
        lib.clocksync_observe.restype = C.c_int64
        lib.clocksync_offset_at.argtypes = [C.c_void_p, C.c_int64]
        lib.clocksync_offset_at.restype = C.c_int64
        lib.clocksync_init(self.buf, block_ns)

    def observe(self, t_rx_ns: int, t_src_ns: int, kind: int) -> int:
        return int(self.lib.clocksync_observe(self.buf, t_rx_ns, t_src_ns, kind))

    def offset_at(self, t_ns: int) -> int:
        return int(self.lib.clocksync_offset_at(self.buf, t_ns))


class Core:
    """ctypes wrapper around core.c. Also usable offline with a simulated clock."""

    def __init__(self, cfg: dict[str, Any], lib_path: Path = LIB_PATH) -> None:
        if not lib_path.exists():
            raise FileNotFoundError(f"{lib_path} not found: run `make -C tests lib` first")
        self.lib = C.CDLL(str(lib_path))
        self.lib.core_sizeof.restype = C.c_uint32
        self.buf = C.create_string_buffer(self.lib.core_sizeof())
        self.core = C.byref(self.buf)
        self.cfg = core_cfg_from_yaml(cfg, self.lib)
        self.lib.core_init(self.core, C.byref(self.cfg))
        self.tel = CoreTel()
        self.out = (PlanOut * BANKS)()
        self.n_nozzles = int(cfg["boom"]["n_nozzles"])

    def telemetry(self, t_rx_ns: int, t_sample_ns: int, n: float, e: float, vn: float,
                  ve: float, yaw: float) -> None:
        t = self.tel
        t.valid, t.seq, t.t_rx_ns = 1, t.seq + 1, t_rx_ns
        s = t.state
        s.n_m, s.e_m, s.vn_mps, s.ve_mps, s.yaw_rad, s.t_sample_ns = n, e, vn, ve, yaw, t_sample_ns

    def heartbeat(self, now_ns: int, frames_done: int, flags: int) -> None:
        self.lib.core_on_heartbeat(self.core, C.c_int64(now_ns), C.c_uint32(frames_done),
                                   C.c_uint32(flags))

    def detection(self, d: proto.Detection, now_ns: int) -> int:
        sd = SpotDet(d.n_m, d.e_m, d.radius_m, d.conf, d.det_id, d.cls, 0)
        return int(self.lib.core_add_detection(self.core, C.byref(sd), C.byref(self.tel),
                                               C.c_int64(now_ns)))

    def command(self, op: int, arg16: int, arg32: int) -> None:
        if op == proto.CMD_START_RUN:
            self.lib.core_start_run(self.core, C.c_uint32(arg32))
        elif op == proto.CMD_STOP_RUN:
            self.lib.core_stop_run(self.core)
        elif op == proto.CMD_SET_FALLBACK:
            self.lib.core_set_fallback(self.core, C.c_int(arg16))
        elif op == proto.CMD_ALL_OFF:
            self.lib.core_all_off(self.core)

    def tick(self, now_ns: int) -> list[tuple[int, int, int, int, PlanTag]]:
        """Run one tick. Returns edges as (bank, nozzle, state, cause, tag)."""
        self.lib.core_tick(self.core, C.byref(self.tel), C.c_int64(now_ns), self.out)
        edges = []
        for bank in range(BANKS):
            o = self.out[bank]
            if not (o.set_mask | o.clr_mask):
                continue
            for nz in range(self.n_nozzles):
                bit = 1 << nz
                if o.clr_mask & bit:
                    edges.append((bank, nz, 0, o.cause, o.tag[nz]))
                if o.set_mask & bit:
                    edges.append((bank, nz, 1, o.cause, o.tag[nz]))
        return edges

    def status(self) -> SpotStatus:
        st = SpotStatus()
        self.lib.core_fill_status(self.core, C.byref(st))
        return st


def run(args: argparse.Namespace) -> None:
    cfg = load_config(args.config)
    net = cfg["network"]
    core = Core(cfg)
    tick_ns = int(cfg["planner"]["tick_ms"] * 1e6)

    mav_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    mav_sock.bind(("127.0.0.1", args.mav_port))
    spot_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    spot_sock.bind(("127.0.0.1", int(net["guest_spot_port"])))
    out = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    host = ("127.0.0.1", int(net["host_spot_port"]))
    parser = mav.MAVLink(None)
    parser.robust_parsing = True

    yaw = 0.0
    clock = ClockSync(core.lib)
    offset_ns = 0
    seq = run_id = 0
    tel_rx = det_rx = det_bad = overruns = 0
    next_tick = steady_ns() + tick_ns
    next_status = next_tick
    print(f"refsched (host reference, not the QNX target): mav :{args.mav_port}, "
          f"spot :{net['guest_spot_port']} -> :{net['host_spot_port']}", flush=True)

    while True:
        now = steady_ns()
        if now < next_tick:
            select.select([mav_sock, spot_sock], [], [], (next_tick - now) / 1e9)
        for sock in (mav_sock, spot_sock):
            while True:
                try:
                    data = sock.recv(65535, socket.MSG_DONTWAIT)
                except BlockingIOError:
                    break
                now = steady_ns()
                if sock is mav_sock:
                    try:
                        msgs = parser.parse_buffer(data) or []
                    except mav.MAVError:
                        continue
                    for m in msgs:
                        kind = m.get_type()
                        if kind == "ATTITUDE":
                            yaw = m.yaw
                        elif kind == "TIMESYNC":
                            # as in the QNX bridge: PX4's own send stamps carry the clock
                            if m.tc1 == 0 and m.ts1 > 0 and m.get_srcComponent() == 1:
                                offset_ns = clock.observe(now, m.ts1, ClockSync.SENT)
                        elif kind == "LOCAL_POSITION_NED":
                            tel_rx += 1
                            offset_ns = clock.observe(now, m.time_boot_ms * 1_000_000,
                                                      ClockSync.SAMPLE)
                            # A constant lag of the PX4 estimate is not compensated on
                            # purpose: detections are georeferenced with the same estimate,
                            # so the lag cancels between seeing a weed and spraying it.
                            core.telemetry(now, m.time_boot_ms * 1_000_000 + offset_ns,
                                           m.x, m.y, m.vx, m.vy, yaw)
                    continue
                hdr = proto.parse_hdr(data)
                if hdr is None:
                    det_bad += 1
                elif hdr.type == proto.DET:
                    parsed = proto.parse_det(data)
                    if parsed is None:
                        det_bad += 1
                        continue
                    for d in parsed[2]:
                        det_rx += 1
                        core.detection(d, now)
                elif hdr.type == proto.HB and len(data) >= proto.HDR.size + proto.HB_BODY.size:
                    _host_ns, frames, flags = proto.HB_BODY.unpack_from(data, proto.HDR.size)
                    core.heartbeat(now, frames, flags)
                elif hdr.type == proto.CMD and len(data) >= proto.HDR.size + proto.CMD_BODY.size:
                    op, arg16, arg32, _argf = proto.CMD_BODY.unpack_from(data, proto.HDR.size)
                    if op == proto.CMD_START_RUN:
                        run_id = hdr.run_id
                    core.command(op, arg16, arg32)
                else:
                    det_bad += 1

        now = steady_ns()
        if now < next_tick:
            continue
        if now - next_tick > tick_ns:
            overruns += 1
            next_tick = now
        next_tick += tick_ns

        edges = core.tick(now)
        offset_ns = clock.offset_at(now)
        if edges:
            seq += 1
            body = [proto.pack_hdr(proto.EDGE, seq, run_id), proto.EDGE_BATCH.pack(len(edges), 0)]
            for bank, nz, state, cause, tag in edges:
                body.append(proto.EDGE_ITEM.pack(now, (now - offset_ns) // 1000, tag.window_id,
                                                 tag.planned_s_m, tag.u_n, tag.u_e, bank, nz,
                                                 state, cause))
            out.sendto(b"".join(body), host)

        if now >= next_status:
            next_status = now + 100_000_000
            st = core.status()
            st.qnx_ns, st.offset_ns = now, offset_ns
            st.overruns, st.tel_rx, st.det_rx, st.det_bad = overruns, tel_rx, det_rx, det_bad
            seq += 1
            out.sendto(proto.pack_hdr(proto.STATUS, seq, run_id) + bytes(st), host)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--config", default=None)
    ap.add_argument("--mav-port", type=int, default=14650,
                    help="where mav_relay sends guest telemetry (use --guest-port there)")
    try:
        run(ap.parse_args())
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
