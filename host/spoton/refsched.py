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
import time
from pathlib import Path
from typing import Any

from pymavlink.dialects.v20 import common as mav

from . import proto
from .config import REPO_ROOT, load_config

LIB_PATH = REPO_ROOT / "tests" / "build" / "libspotplan.so"
BANKS, MAX_NOZZLES = 3, 8
MODES = {"full": 0, "distance": 1, "time": 2}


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
    ]


class CoreCfg(C.Structure):
    _fields_ = [
        ("plan", PlanCfg),
        ("tel_timeout_s", C.c_double), ("hb_timeout_s", C.c_double),
        ("frames_stall_s", C.c_double), ("tel_fresh_needed", C.c_int),
        ("v_max_mps", C.c_double), ("visible_ahead_m", C.c_double), ("fallback", C.c_int),
    ]


class PlanState(C.Structure):
    _fields_ = [("n_m", C.c_double), ("e_m", C.c_double), ("vn_mps", C.c_double),
                ("ve_mps", C.c_double), ("yaw_rad", C.c_double), ("t_sample_ns", C.c_int64)]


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


def core_cfg_from_yaml(cfg: dict[str, Any]) -> CoreCfg:
    """Same mapping as qnx/spraysched/conf.c applies to the generated spoton.conf."""
    pl, boom, cam = cfg["planner"], cfg["boom"], cfg["camera"]
    cc = CoreCfg()
    p = cc.plan
    p.n_nozzles = int(boom["n_nozzles"])
    p.max_windows_per_nozzle = int(pl["max_windows_per_nozzle"])
    for i, name in enumerate(boom["banks"]):
        p.mode[i] = MODES[name]
    p.spacing_m, p.band_m, p.x_boom_m = boom["spacing_m"], boom["band_m"], boom["x_boom_m"]
    p.tick_s = pl["tick_ms"] / 1000.0
    p.lag_open_s, p.lag_close_s = pl["lag_open_s"], pl["lag_close_s"]
    p.drift_tau_s, p.margin_m, p.gap_merge_m = pl["drift_tau_s"], pl["margin_m"], pl["gap_merge_m"]
    p.v_nom_mps, p.v_min_mps = pl["v_nom_mps"], pl["v_min_mps"]
    p.min_on_s, p.min_off_s = pl["min_on_s"], pl["min_off_s"]
    p.heading_tol_deg = pl["heading_tol_deg"]
    p.heading_drop_s = pl.get("heading_drop_s", 2.0)
    p.extrap_max_s = pl["extrap_max_s"]
    p.conf_min = cfg["detector"]["conf_min"]
    cc.tel_timeout_s = pl["tel_timeout_ms"] / 1000.0
    cc.hb_timeout_s = pl["hb_timeout_ms"] / 1000.0
    cc.frames_stall_s = pl.get("frames_stall_s", 1.0)
    cc.tel_fresh_needed = int(pl.get("tel_fresh_needed", 3))
    cc.v_max_mps = pl["v_max_mps"]
    cc.visible_ahead_m = cam["ahead_m"] + cam["footprint_m"][0] / 2.0
    cc.fallback = proto.FALLBACK_BLANKET if pl["fallback"] == "blanket" else proto.FALLBACK_STOP
    return cc


class ClockSync:
    """ctypes wrapper around qnx/common/clocksync.c (the QNX bridge uses the same code)."""

    def __init__(self, lib: C.CDLL, block_ns: int = 500_000_000) -> None:
        self.lib = lib
        self.buf = C.create_string_buffer(512)  # larger than clocksync_t
        lib.clocksync_init.argtypes = [C.c_void_p, C.c_int64]
        lib.clocksync_update.argtypes = [C.c_void_p, C.c_int64, C.c_int64]
        lib.clocksync_update.restype = C.c_int64
        lib.clocksync_offset_at.argtypes = [C.c_void_p, C.c_int64]
        lib.clocksync_offset_at.restype = C.c_int64
        lib.clocksync_init(self.buf, block_ns)

    def update(self, t_rx_ns: int, t_src_ns: int) -> int:
        return int(self.lib.clocksync_update(self.buf, t_rx_ns, t_src_ns))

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
        self.cfg = core_cfg_from_yaml(cfg)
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
    next_tick = time.monotonic_ns() + tick_ns
    next_status = next_tick
    print(f"refsched (host reference, not the QNX target): mav :{args.mav_port}, "
          f"spot :{net['guest_spot_port']} -> :{net['host_spot_port']}", flush=True)

    while True:
        now = time.monotonic_ns()
        if now < next_tick:
            select.select([mav_sock, spot_sock], [], [], (next_tick - now) / 1e9)
        for sock in (mav_sock, spot_sock):
            while True:
                try:
                    data = sock.recv(65535, socket.MSG_DONTWAIT)
                except BlockingIOError:
                    break
                now = time.monotonic_ns()
                if sock is mav_sock:
                    try:
                        msgs = parser.parse_buffer(data) or []
                    except mav.MAVError:
                        continue
                    for m in msgs:
                        kind = m.get_type()
                        if kind == "ATTITUDE":
                            yaw = m.yaw
                        elif kind == "LOCAL_POSITION_NED":
                            tel_rx += 1
                            offset_ns = clock.update(now, m.time_boot_ms * 1_000_000)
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

        now = time.monotonic_ns()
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
