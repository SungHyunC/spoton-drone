"""The perception process stops in order on SIGTERM, which is how a flight ends it.

A process that is cut off instead leaves a Rerun recording without its footer
(`rerun rrd verify` reports "Missing RRD footer") and loses the rows that det.csv still
had in its buffer. Both happened before the process handled the signal.
"""

from __future__ import annotations

import os
import shutil
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "host"))

from spoton.config import load_config
from spoton.field import ensure_field


def free_udp_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def test_sigterm_ends_perception_in_order(tmp_path: Path) -> None:
    cfg = load_config()
    cfg["field"]["n_range_m"] = [20.0, 32.0]        # the small field of test_perception_chain
    cfg["field"]["weed_density_per_100m2"] = 40
    ensure_field(cfg, "_test_small", seed=7)
    # Ports of its own and no guest: a flight may be in progress on this machine.
    cfg["network"]["tee_perception_port"] = free_udp_port()
    cfg["network"]["guest_ip"] = "127.0.0.1"
    cfg["network"]["guest_spot_port"] = free_udp_port()
    cfg_path = tmp_path / "spoton.yaml"
    cfg_path.write_text(yaml.safe_dump(cfg), encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if k not in ("SPOTON_GUEST_IP", "SPOTON_CONFIG")}
    env.update(PYTHONPATH=str(ROOT / "host"), PYTHONUNBUFFERED="1")
    log_path = tmp_path / "perception.log"
    with open(log_path, "wb") as log:
        proc = subprocess.Popen(
            [sys.executable, "-m", "spoton.perception", "--config", str(cfg_path),
             "--field", "_test_small", "--run-dir", str(tmp_path), "--rerun-save",
             "--recording-id", "test-stop"],
            stdout=log, stderr=subprocess.STDOUT, env=env, cwd=ROOT)
        try:
            deadline = time.monotonic() + 60.0
            while b"sending to" not in log_path.read_bytes():    # printed before the loop
                assert proc.poll() is None, log_path.read_text(errors="replace")
                assert time.monotonic() < deadline, "perception did not start"
                time.sleep(0.1)
            time.sleep(0.3)                                      # a few heartbeats in the loop
            proc.send_signal(signal.SIGTERM)
            code = proc.wait(timeout=20)
        finally:
            if proc.poll() is None:
                proc.kill()
    out = log_path.read_text(errors="replace")
    assert code == 0, out
    assert "perception: stopped after frame 0" in out, out      # no pose came: no frame
    assert (tmp_path / "det.csv").read_text(encoding="utf-8").split() == [
        "capture_px4_us,frame_id,det_id,n,e,r,conf"]
    rerun = shutil.which("rerun", path=str(Path(sys.executable).parent))
    if rerun:                                                    # the CLI of rerun-sdk
        res = subprocess.run([rerun, "rrd", "verify", str(tmp_path / "camera.rrd")],
                             capture_output=True, text=True)
        assert res.returncode == 0, res.stdout + res.stderr
