"""SPOT wire protocol (host side). Keep in sync with qnx/common/spoton_proto.h.

Little-endian, packed. tests/test_proto.py compares these sizes with the C structs.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass

MAGIC = 0x544F5053  # b"SPOT" on the wire
VERSION = 1

DET, HB, CMD, EDGE, STATUS = 1, 2, 3, 4, 5

DET_MAX = 32
EDGE_MAX = 32

CLS_WEED, CLS_CROP = 1, 2

CMD_START_RUN, CMD_STOP_RUN, CMD_SET_FALLBACK, CMD_ALL_OFF = 1, 2, 3, 4
FALLBACK_STOP, FALLBACK_BLANKET = 0, 1

CAUSE_NAMES = (
    "PLAN", "TEL_STALE", "DET_STALE", "WATCHDOG", "MANUAL", "RESTART", "BLANKET", "STOP", "SLOW",
    "CTRL_GONE",
)
(CAUSE_PLAN, CAUSE_TEL_STALE, CAUSE_DET_STALE, CAUSE_WATCHDOG, CAUSE_MANUAL,
 CAUSE_RESTART, CAUSE_BLANKET, CAUSE_STOP, CAUSE_SLOW, CAUSE_CTRL_GONE) = range(10)

FAILSAFE_NAMES = ("NONE", "TEL_STALE", "DET_STALE", "BOOM_DOWN")

ADVISORY_OVERSPEED = 0x01
ADVISORY_LOOKAHEAD_SHORT = 0x02

HDR = struct.Struct("<IHHII")
DET_BATCH = struct.Struct("<QIHH")
DET_ITEM = struct.Struct("<4fIHH")
HB_BODY = struct.Struct("<QII")
CMD_BODY = struct.Struct("<HHIf")
EDGE_BATCH = struct.Struct("<HH")
EDGE_ITEM = struct.Struct("<QQI3f4B")
STATUS_BODY = struct.Struct("<Qq11I4f4B")

# name -> size, same names as tests/proto_sizes.c prints
SIZES: dict[str, int] = {
    "hdr": HDR.size,
    "det_batch": DET_BATCH.size,
    "det": DET_ITEM.size,
    "hb": HB_BODY.size,
    "cmd": CMD_BODY.size,
    "edge_batch": EDGE_BATCH.size,
    "edge": EDGE_ITEM.size,
    "status": STATUS_BODY.size,
}


@dataclass(frozen=True)
class Header:
    type: int
    seq: int
    run_id: int


@dataclass(frozen=True)
class Detection:
    n_m: float
    e_m: float
    radius_m: float
    conf: float
    det_id: int
    cls: int = CLS_WEED


@dataclass(frozen=True)
class Edge:
    qnx_ns: int
    px4_us_est: int
    window_id: int
    planned_s_m: float
    u_n: float
    u_e: float
    bank: int
    nozzle: int
    state: int
    cause: int


STATUS_FIELDS = (
    "qnx_ns", "offset_ns",
    "ticks", "overruns", "tel_rx", "det_rx", "det_bad", "det_dropped",
    "windows_active", "windows_late", "windows_missed", "boom_restarts", "boom_down_ms",
    "tel_age_ms", "hb_age_ms", "v_mps", "lookahead_need_m",
    "failsafe", "fallback", "advisory", "out0",
)


def pack_hdr(msg_type: int, seq: int, run_id: int) -> bytes:
    return HDR.pack(MAGIC, VERSION, msg_type, seq & 0xFFFFFFFF, run_id & 0xFFFFFFFF)


def pack_det(seq: int, run_id: int, capture_px4_us: int, frame_id: int,
             dets: list[Detection], flags: int = 0) -> bytes:
    if len(dets) > DET_MAX:
        raise ValueError(f"too many detections for one datagram: {len(dets)} > {DET_MAX}")
    out = [pack_hdr(DET, seq, run_id), DET_BATCH.pack(capture_px4_us, frame_id, len(dets), flags)]
    out += [DET_ITEM.pack(d.n_m, d.e_m, d.radius_m, d.conf, d.det_id, d.cls, 0) for d in dets]
    return b"".join(out)


def pack_hb(seq: int, run_id: int, host_ns: int, frames_done: int, flags: int = 1) -> bytes:
    return pack_hdr(HB, seq, run_id) + HB_BODY.pack(host_ns, frames_done & 0xFFFFFFFF, flags)


def pack_cmd(seq: int, run_id: int, op: int, arg16: int = 0, arg32: int = 0,
             argf: float = 0.0) -> bytes:
    return pack_hdr(CMD, seq, run_id) + CMD_BODY.pack(op, arg16, arg32, argf)


def parse_hdr(data: bytes) -> Header | None:
    """Return the header, or None if the datagram is not a valid SPOT message."""
    if len(data) < HDR.size:
        return None
    magic, version, msg_type, seq, run_id = HDR.unpack_from(data, 0)
    if magic != MAGIC or version != VERSION:
        return None
    return Header(msg_type, seq, run_id)


def parse_edges(data: bytes) -> list[Edge]:
    """Parse the body of an EDGE datagram (header already validated)."""
    off = HDR.size
    if len(data) < off + EDGE_BATCH.size:
        return []
    count, _pad = EDGE_BATCH.unpack_from(data, off)
    off += EDGE_BATCH.size
    if count > EDGE_MAX or len(data) < off + count * EDGE_ITEM.size:
        return []
    return [Edge(*EDGE_ITEM.unpack_from(data, off + i * EDGE_ITEM.size)) for i in range(count)]


def parse_status(data: bytes) -> dict[str, float | int] | None:
    """Parse the body of a STATUS datagram (header already validated)."""
    if len(data) < HDR.size + STATUS_BODY.size:
        return None
    return dict(zip(STATUS_FIELDS, STATUS_BODY.unpack_from(data, HDR.size), strict=True))


def parse_det(data: bytes) -> tuple[int, int, list[Detection]] | None:
    """Parse a DET datagram body: (capture_px4_us, frame_id, detections). Used by tests."""
    off = HDR.size
    if len(data) < off + DET_BATCH.size:
        return None
    capture_us, frame_id, count, _flags = DET_BATCH.unpack_from(data, off)
    off += DET_BATCH.size
    if count > DET_MAX or len(data) != off + count * DET_ITEM.size:
        return None
    dets = []
    for i in range(count):
        n, e, r, conf, det_id, cls, _res = DET_ITEM.unpack_from(data, off + i * DET_ITEM.size)
        dets.append(Detection(n, e, r, conf, det_id, cls))
    return capture_us, frame_id, dets
