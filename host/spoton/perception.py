"""Perception process: pose -> virtual camera -> detector -> SPOT DET / HB to the guest.

Runs as its own process on purpose: `kill -9` of this process is the detector
failure shown in the demo. Frames are rendered with the true pose; detections are
converted to world coordinates with the estimated pose of the same instant.

SIGTERM and SIGINT are the orderly stop at the end of a flight: the loop ends, det.csv
is closed and the Rerun recording is finished (a recording that is cut off has no
footer). The injected failure is SIGKILL, which leaves no time for any of that.

Usage: python -m spoton.perception --run-dir experiments/runs/<run_id> --run-id N
"""

from __future__ import annotations

import argparse
import math
import select
import signal
import socket
import time
from pathlib import Path
from typing import Any

from . import proto, viz
from .camera import Camera, Pose
from .config import load_config
from .detector_hsv import HsvDetector
from .field import load_field
from .mavio import TeeLink
from .traj import CsvLog

DEDUP_DIST_M = 0.05
DEDUP_WINDOW_S = 0.5


def make_detector(cfg: dict[str, Any]) -> Any:
    kind = cfg["detector"]["kind"]
    if kind == "hsv":
        return HsvDetector(cfg)
    if kind == "nn":
        from .detector_nn import NnDetector  # optional dependency (torch)
        return NnDetector(cfg)
    raise ValueError(f"unknown detector.kind: {kind}")


def run(args: argparse.Namespace) -> None:
    cfg = load_config(args.config)
    net = cfg["network"]
    guest = (args.guest_ip or net["guest_ip"], int(net["guest_spot_port"]))
    field = load_field(args.field or cfg["run"]["field"])
    cam = Camera(cfg, field)
    detector = make_detector(cfg)
    conf_min = float(cfg["detector"]["conf_min"])
    link = TeeLink(int(net["tee_perception_port"]), int(net["relay_port"]), compid=191)
    out = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    stop = False

    def on_signal(_sig: int, _frame: Any) -> None:
        nonlocal stop
        stop = True

    # Before the files are opened, so that a stop during start-up closes them as well.
    signal.signal(signal.SIGTERM, on_signal)
    signal.signal(signal.SIGINT, on_signal)

    det_log = None
    if args.run_dir:
        det_log = CsvLog(Path(args.run_dir) / "det.csv",
                         ("capture_px4_us", "frame_id", "det_id", "n", "e", "r", "conf"))
    use_viz = args.rerun_connect is not None or args.rerun_save
    if use_viz:
        viz.init("spoton", recording_id=args.recording_id, connect=args.rerun_connect,
                 save=(Path(args.run_dir) / "camera.rrd") if args.rerun_save and args.run_dir
                 else None)

    frame_dt = 1.0 / float(cfg["camera"]["fps"])
    hb_dt = 1.0 / float(cfg["detector"]["hb_hz"])
    px_to_m = cam.m_per_px_across
    seq = frame_id = det_id = 0
    recent: list[tuple[float, float, float]] = []  # (host time, n, e) of detections sent
    now = time.monotonic()
    next_frame, next_hb, t_report = now, now, now
    last_capture_us = -1
    n_sent = 0
    print(f"perception: {cfg['detector']['kind']} detector, {cfg['camera']['fps']} fps, "
          f"sending to {guest[0]}:{guest[1]}", flush=True)

    while not stop:
        now = time.monotonic()
        wait = max(0.0, min(next_frame, next_hb) - now)
        select.select([link], [], [], wait)  # at most one frame or heartbeat period
        link.poll()
        now = time.monotonic()

        if now >= next_hb:
            next_hb += hb_dt
            if next_hb < now:
                next_hb = now + hb_dt
            seq += 1
            try:
                out.sendto(proto.pack_hb(seq, args.run_id, time.monotonic_ns(), frame_id), guest)
            except OSError:
                pass

        if now < next_frame:
            continue
        next_frame += frame_dt
        if next_frame < now:
            next_frame = now + frame_dt

        true = link.truth or link.est
        if true is None or true.t_us == last_capture_us:
            continue  # no pose yet, or no new pose since the last frame
        last_capture_us = true.t_us
        est = link.est_at(true.t_us) or true
        speed = math.hypot(true.vn, true.ve)
        frame = cam.render(Pose(true.n, true.e, true.yaw), speed)
        frame_id += 1
        est_pose = Pose(est.n, est.e, est.yaw)

        dets: list[proto.Detection] = []
        boxes = []
        recent = [r for r in recent if now - r[0] < DEDUP_WINDOW_S]
        for d in detector.detect(frame):
            if d.conf < conf_min:
                continue
            boxes.append(d.box)
            n, e = cam.pixel_to_world(d.x, d.y, est_pose)
            if not args.no_dedup and any(
                    math.hypot(n - rn, e - re) < DEDUP_DIST_M for _, rn, re in recent):
                continue
            recent.append((now, n, e))
            det_id += 1
            dets.append(proto.Detection(n, e, d.radius_px * px_to_m, d.conf, det_id))
            if det_log:
                det_log.row((true.t_us, frame_id, det_id, round(n, 4), round(e, 4),
                             round(d.radius_px * px_to_m, 4), round(d.conf, 3)))

        if det_log and dets:
            det_log.flush()  # on file before it is sent: det.csv holds what the guest got
        for i in range(0, len(dets), proto.DET_MAX):
            seq += 1
            try:
                out.sendto(proto.pack_det(seq, args.run_id, true.t_us, frame_id,
                                          dets[i:i + proto.DET_MAX]), guest)
            except OSError:
                pass
        n_sent += len(dets)
        if use_viz and frame_id % 3 == 0:
            viz.log_camera(true.t_us, frame, boxes)
        if now - t_report >= 5.0:
            t_report = now
            print(f"perception: frame {frame_id}, detections sent {n_sent}, "
                  f"truth={'yes' if link.truth else 'no'}", flush=True)

    if det_log:
        det_log.close()
    print(f"perception: stopped after frame {frame_id}, detections sent {n_sent}", flush=True)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--config", default=None)
    ap.add_argument("--guest-ip", default=None)
    ap.add_argument("--field", default=None)
    ap.add_argument("--run-dir", default=None, help="write det.csv here")
    ap.add_argument("--run-id", type=int, default=0)
    ap.add_argument("--no-dedup", action="store_true",
                    help="send every detection of every frame")
    ap.add_argument("--rerun-connect", nargs="?", const="", default=None, metavar="URL",
                    help="stream camera frames to a running Rerun viewer")
    ap.add_argument("--rerun-save", action="store_true", help="write camera.rrd in the run dir")
    ap.add_argument("--recording-id", default=None, help="Rerun recording id (the run name)")
    try:
        run(ap.parse_args())
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
