"""Host tests of the OS-independent C code that runs on the QNX guest.

Loads tests/build/libspotplan.so and libspotbridge.so (built by `make -C tests lib`)
through ctypes: the config mapping, SPOT datagram validation and MAVLink parsing are
exercised with the same bytes the host really sends.
"""

from __future__ import annotations

import ctypes as C
import math
import struct
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "host"))

from pymavlink.dialects.v20 import common as mav  # noqa: E402
from spoton import proto  # noqa: E402
from spoton.config import load_config  # noqa: E402
from spoton.guestconf import guest_conf  # noqa: E402

BUILD = ROOT / "tests" / "build"
IO_MAX = 0x1FF
IPC_TEL, IPC_DET, IPC_HB, IPC_CMD = IO_MAX + 1, IO_MAX + 2, IO_MAX + 3, IO_MAX + 4


def load(name: str) -> C.CDLL:
    path = BUILD / name
    if not path.exists():
        pytest.skip(f"{path} not built (make -C tests lib)")
    return C.CDLL(str(path))


# -- spoton.conf -> core_cfg_t -------------------------------------------------

def test_conf_mapping_matches_yaml() -> None:
    from spoton.refsched import CoreCfg, core_cfg_from_yaml

    lib = load("libspotplan.so")
    cfg = load_config(None)
    cc: CoreCfg = core_cfg_from_yaml(cfg, lib)
    pl, boom, cam = cfg["planner"], cfg["boom"], cfg["camera"]
    assert cc.plan.n_nozzles == boom["n_nozzles"]
    assert list(cc.plan.mode) == [{"full": 0, "distance": 1, "time": 2}[b] for b in boom["banks"]]
    assert cc.plan.tick_s == pytest.approx(pl["tick_ms"] / 1000.0)
    for key in ("lag_open_s", "lag_close_s", "drift_tau_s", "margin_m", "gap_merge_m",
                "v_nom_mps", "v_min_mps", "min_on_s", "min_off_s", "heading_tol_deg",
                "extrap_max_s"):
        assert getattr(cc.plan, key) == pytest.approx(pl[key]), key
    assert cc.plan.spacing_m == pytest.approx(boom["spacing_m"])
    assert cc.plan.conf_min == pytest.approx(cfg["detector"]["conf_min"])
    assert cc.tel_timeout_s == pytest.approx(pl["tel_timeout_ms"] / 1000.0)
    assert cc.hb_timeout_s == pytest.approx(pl["hb_timeout_ms"] / 1000.0)
    assert cc.v_max_mps == pytest.approx(pl["v_max_mps"])
    assert cc.visible_ahead_m == pytest.approx(cam["ahead_m"] + cam["footprint_m"][0] / 2.0)
    assert cc.fallback == (1 if pl["fallback"] == "blanket" else 0)


def test_conf_reports_missing_key() -> None:
    from spoton.refsched import CoreCfg

    lib = load("libspotplan.so")
    text = "\n".join(line for line in guest_conf(load_config(None)).splitlines()
                     if not line.startswith("planner.lag_open_s"))
    err = C.create_string_buffer(128)
    rc = lib.sched_conf_from_text(text.encode(), C.byref(CoreCfg()), err, C.c_size_t(128))
    assert rc != 0
    assert b"planner.lag_open_s" in err.value


def test_conf_blanket_bounds() -> None:
    from spoton.refsched import CoreCfg, core_cfg_from_yaml

    lib = load("libspotplan.so")
    cfg = load_config(None)
    assert core_cfg_from_yaml(cfg, lib).blanket_bounded == 0
    cfg["planner"].update(blanket_n_min_m=20.0, blanket_n_max_m=100.0)
    cc: CoreCfg = core_cfg_from_yaml(cfg, lib)
    assert (cc.blanket_bounded, cc.blanket_n_min_m, cc.blanket_n_max_m) == (1, 20.0, 100.0)
    cfg["planner"]["blanket_n_max_m"] = 20.0  # empty field
    with pytest.raises(ValueError, match="blanket_n"):
        core_cfg_from_yaml(cfg, lib)
    del cfg["planner"]["blanket_n_max_m"]  # only one of the two
    with pytest.raises(ValueError, match="blanket_n"):
        core_cfg_from_yaml(cfg, lib)


# -- SPOT datagram validation ----------------------------------------------------

class IpcBuf(C.Structure):
    _fields_ = [("raw", C.c_uint8 * 1024)]


def parse(lib: C.CDLL, data: bytes) -> tuple[int, bytes]:
    lib.spot_rx_parse.argtypes = [C.c_char_p, C.c_size_t, C.c_void_p, C.POINTER(C.c_size_t)]
    buf = IpcBuf()
    n = C.c_size_t(0)
    kind = lib.spot_rx_parse(data, len(data), C.byref(buf), C.byref(n))
    return kind, bytes(buf.raw[: n.value])


def test_spot_rx_accepts_host_datagrams() -> None:
    lib = load("libspotbridge.so")
    dets = [proto.Detection(12.5, -0.75, 0.08, 0.9, 41, 1),
            proto.Detection(13.0, 0.25, 0.1, 0.8, 42, 1)]
    kind, msg = parse(lib, proto.pack_det(7, 3, 123456789, 55, dets))
    assert kind == IPC_DET
    mtype, count, run_id = struct.unpack_from("<HHI", msg, 0)
    assert (mtype, count, run_id) == (IPC_DET, 2, 3)
    assert len(msg) == 8 + 16 + 2 * 24
    capture, frame, n, _flags = struct.unpack_from("<QIHH", msg, 8)
    assert (capture, frame, n) == (123456789, 55, 2)
    n_m, e_m, r, conf, det_id, cls, _ = struct.unpack_from("<4fIHH", msg, 24 + 24)
    assert (round(n_m, 3), round(e_m, 3), det_id, cls) == (13.0, 0.25, 42, 1)
    assert math.isclose(r, 0.1, rel_tol=1e-6) and math.isclose(conf, 0.8, rel_tol=1e-6)

    kind, msg = parse(lib, proto.pack_hb(8, 3, 999, 1234))
    assert kind == IPC_HB and len(msg) == 8 + 16
    assert struct.unpack_from("<QII", msg, 8) == (999, 1234, 1)

    kind, msg = parse(lib, proto.pack_cmd(9, 3, proto.CMD_START_RUN, 0, 3))
    assert kind == IPC_CMD
    assert struct.unpack_from("<HHIf", msg, 8)[:3] == (proto.CMD_START_RUN, 0, 3)


def test_spot_rx_rejects_bad_datagrams() -> None:
    lib = load("libspotbridge.so")
    good = proto.pack_det(1, 1, 1, 1, [proto.Detection(1.0, 2.0, 0.1, 0.9, 1, 1)])
    assert parse(lib, good)[0] == IPC_DET
    assert parse(lib, b"")[0] == 0
    assert parse(lib, good[:10])[0] == 0                                  # shorter than a header
    assert parse(lib, b"XXXX" + good[4:])[0] == 0                         # magic
    assert parse(lib, good[:4] + struct.pack("<H", 99) + good[6:])[0] == 0  # version
    assert parse(lib, good[:6] + struct.pack("<H", 77) + good[8:])[0] == 0  # type
    assert parse(lib, good[:-1])[0] == 0                                  # truncated
    assert parse(lib, good + b"\0")[0] == 0                               # trailing byte
    lying = bytearray(good)
    struct.pack_into("<H", lying, 16 + 12, 200)                           # count beyond the maximum
    assert parse(lib, bytes(lying))[0] == 0
    nan = bytearray(good)
    struct.pack_into("<f", nan, 16 + 16, float("nan"))
    assert parse(lib, bytes(nan))[0] == 0
    assert parse(lib, proto.pack_cmd(1, 1, 99, 0, 0))[0] == 0             # unknown command
    edge_type = good[:6] + struct.pack("<H", proto.EDGE) + good[8:]       # host must not send EDGE
    assert parse(lib, edge_type)[0] == 0


# -- MAVLink ---------------------------------------------------------------------

class TelSample(C.Structure):
    _fields_ = [("time_boot_ms", C.c_uint32), ("n", C.c_float), ("e", C.c_float),
                ("d", C.c_float), ("vn", C.c_float), ("ve", C.c_float), ("vd", C.c_float),
                ("yaw", C.c_float)]


class TelParser(C.Structure):
    _fields_ = [("yaw", C.c_float), ("have_yaw", C.c_int), ("px4_sysid", C.c_uint8),
                ("n_heartbeat", C.c_uint32), ("n_attitude", C.c_uint32),
                ("n_local_pos", C.c_uint32), ("n_other", C.c_uint32),
                ("n_timesync", C.c_uint32), ("n_clock", C.c_int), ("clock_ns", C.c_int64 * 4)]


def test_tel_parser_reads_px4_stream() -> None:
    lib = load("libspotbridge.so")
    px4 = mav.MAVLink(None, srcSystem=1, srcComponent=1)
    parser = TelParser()
    lib.tel_parser_init(C.byref(parser))
    out = (TelSample * 8)()

    def feed(data: bytes) -> int:
        return lib.tel_parser_feed(C.byref(parser), data, C.c_size_t(len(data)), out, 8)

    lp1 = px4.local_position_ned_encode(1000, 1.0, 2.0, -3.0, 4.0, 0.5, 0.0).pack(px4)
    assert feed(lp1) == 0                       # no yaw yet: not usable
    att = px4.attitude_encode(1004, 0.0, 0.0, 1.25, 0.0, 0.0, 0.0).pack(px4)
    hb = px4.heartbeat_encode(mav.MAV_TYPE_QUADROTOR, mav.MAV_AUTOPILOT_PX4, 0, 0, 0).pack(px4)
    lp2 = px4.local_position_ned_encode(1010, 10.5, -2.25, -3.0, 5.0, 0.25, 0.01).pack(px4)
    other = px4.sys_status_encode(0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0).pack(px4)
    datagram = att + hb + other + lp2
    assert feed(datagram[:20]) == 0             # a datagram boundary inside a message is fine
    assert feed(datagram[20:]) == 1
    s = out[0]
    assert s.time_boot_ms == 1010
    assert (s.n, s.e, s.d) == pytest.approx((10.5, -2.25, -3.0))
    assert (s.vn, s.ve) == pytest.approx((5.0, 0.25))
    assert s.yaw == pytest.approx(1.25)
    counts = (parser.n_heartbeat, parser.n_attitude, parser.n_local_pos, parser.n_other)
    assert counts == (1, 1, 2, 1)

    corrupt = bytearray(lp2)
    corrupt[12] ^= 0xFF                         # payload byte: CRC must reject it
    assert feed(bytes(corrupt)) == 0
    assert feed(lp2) == 1                       # and the parser recovers

    # TIMESYNC: only the autopilot's own send stamp (tc1 == 0) is a clock reading
    stamp = px4.timesync_encode(0, 123_456_000_000).pack(px4)
    answer = px4.timesync_encode(5, 123_460_000_000).pack(px4)   # a reply to somebody's request
    gcs = mav.MAVLink(None, srcSystem=255, srcComponent=190)
    foreign = gcs.timesync_encode(0, 99_000_000).pack(gcs)       # not from the autopilot
    assert feed(stamp + answer + foreign + lp2) == 1
    assert parser.n_clock == 1 and parser.clock_ns[0] == 123_456_000_000
    assert parser.n_timesync == 1
    assert feed(lp2) == 1 and parser.n_clock == 0                # the stamps of one datagram
    assert feed(stamp * 6) == 0 and parser.n_clock == 4          # no more than the array holds
    assert parser.n_timesync == 7


def test_tel_messages_built_for_px4() -> None:
    lib = load("libspotbridge.so")
    lib.tel_pack_heartbeat.restype = C.c_size_t
    lib.tel_pack_rate_request.restype = C.c_size_t
    lib.tel_pack_rate_request.argtypes = [C.c_char_p, C.c_uint8, C.c_uint8, C.c_uint8,
                                          C.c_uint32, C.c_double]
    buf = C.create_string_buffer(64)
    rx = mav.MAVLink(None)
    rx.robust_parsing = True

    n = lib.tel_pack_heartbeat(buf, C.c_uint8(1), C.c_uint8(191))
    (hb,) = rx.parse_buffer(buf.raw[:n])
    assert hb.get_type() == "HEARTBEAT"
    assert (hb.get_srcSystem(), hb.get_srcComponent()) == (1, 191)
    assert hb.type == mav.MAV_TYPE_ONBOARD_CONTROLLER

    n = lib.tel_pack_rate_request(buf, 1, 191, 1, 32, 100.0)
    (cmd,) = rx.parse_buffer(buf.raw[:n])
    assert cmd.get_type() == "COMMAND_LONG"
    assert cmd.command == mav.MAV_CMD_SET_MESSAGE_INTERVAL
    assert (cmd.target_system, cmd.target_component) == (1, 1)
    assert cmd.param1 == 32 and cmd.param2 == pytest.approx(10000.0)
    assert (cmd.param3, cmd.param4, cmd.param7) == (0, 0, 0)
