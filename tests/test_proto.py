"""The C wire structs and the Python struct formats must agree."""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "host"))

from spoton import proto  # noqa: E402

# Sizes from docs/SPEC.md section 5 (packed, bytes).
SPEC_SIZES = {"hdr": 16, "det_batch": 16, "det": 24, "hb": 16, "cmd": 12, "edge": 36, "status": 80}


def test_python_sizes_match_spec() -> None:
    for name, size in SPEC_SIZES.items():
        assert proto.SIZES[name] == size, name


def test_c_sizes_match_python(tmp_path: Path) -> None:
    cc = shutil.which("gcc") or shutil.which("cc")
    if cc is None:
        pytest.skip("no host C compiler")
    exe = tmp_path / "proto_sizes"
    subprocess.run(
        [cc, "-std=c11", "-Wall", "-Wextra", "-Werror", "-o", str(exe),
         str(ROOT / "tests" / "proto_sizes.c")],
        check=True,
    )
    out = subprocess.run([str(exe)], check=True, capture_output=True, text=True).stdout
    c_sizes = {name: int(size) for name, size in (line.split() for line in out.splitlines())}
    assert c_sizes == proto.SIZES


def test_magic_is_spot_on_the_wire() -> None:
    assert proto.pack_hdr(proto.HB, 0, 0)[:4] == b"SPOT"


def test_det_round_trip() -> None:
    dets = [proto.Detection(3.0, 0.25, 0.05, 0.9, 7), proto.Detection(4.5, -0.5, 0.1, 0.8, 8)]
    data = proto.pack_det(seq=5, run_id=2, capture_px4_us=123456789, frame_id=42, dets=dets)
    assert len(data) == 16 + 16 + 2 * 24
    hdr = proto.parse_hdr(data)
    assert hdr == proto.Header(proto.DET, 5, 2)
    parsed = proto.parse_det(data)
    assert parsed is not None
    capture_us, frame_id, out = parsed
    assert (capture_us, frame_id) == (123456789, 42)
    assert [d.det_id for d in out] == [7, 8]
    assert out[0].n_m == pytest.approx(3.0) and out[1].e_m == pytest.approx(-0.5)


def test_bad_magic_and_short_packets_are_rejected() -> None:
    good = proto.pack_hb(1, 1, 99, 3)
    assert proto.parse_hdr(good) is not None
    assert proto.parse_hdr(b"XXXX" + good[4:]) is None
    assert proto.parse_hdr(good[:8]) is None


def test_too_many_detections_raise() -> None:
    dets = [proto.Detection(0.0, 0.0, 0.1, 1.0, i) for i in range(proto.DET_MAX + 1)]
    with pytest.raises(ValueError):
        proto.pack_det(0, 0, 0, 0, dets)
