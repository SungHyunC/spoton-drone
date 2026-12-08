"""Recorder: logs one run to experiments/runs/<run_id>/ and feeds the Rerun live view.

Inputs
  relay tee (network.tee_recorder_port): PX4 telemetry, estimated and true pose
  SPOT (network.host_spot_port):         EDGE and STATUS from the QNX bridge

Outputs in the run directory
  run.yaml    config snapshot, git commit, profile, seed, tags
  truth.csv   HIL_STATE_QUATERNION converted to local NED (ground truth)
  est.csv     LOCAL_POSITION_NED + ATTITUDE yaw (what the controller sees)
  edges.csv   every valve edge reported by /dev/boom
  status.csv  SpotOn status at 10 Hz
  recorder.json  message counts, rates, hover offset between truth and estimate

The recorder also asks PX4 (through the relay) for the message rates in px4.rates_hz.

Usage: python -m spoton.recorder --run-dir experiments/runs/<run_id> [--rerun-connect]
"""

from __future__ import annotations

import argparse
import json
import math
import select
import signal
import socket
import subprocess
import time
from pathlib import Path
from typing import Any

import numpy as np
import yaml

from . import proto, viz
from .camera import Camera, Pose
from .config import REPO_ROOT, load_config, nozzle_offsets_m
from .field import Field, load_field, load_truth
from .hostclock import steady_ns
from .mavio import Sample, TeeLink, truth_stream
from .traj import POSE_COLUMNS, CsvLog

EDGE_COLUMNS = ("qnx_ns", "px4_us_est", "window_id", "planned_s_m", "u_n", "u_e", "bank",
                "nozzle", "state", "cause", "host_rx_ns")
VIZ_DT_S = 0.2


def git_commit() -> str:
    """The commit a run was flown from, with "-dirty" when the working tree differs from it.

    experiments/summary/ and experiments/summary_sorter/ are left out of that comparison:
    they are what the report writes from finished runs, and a suite writes them between its
    runs.
    """
    try:
        out = subprocess.run(["git", "-C", str(REPO_ROOT), "rev-parse", "--short", "HEAD"],
                             capture_output=True, text=True, check=True).stdout.strip()
        dirty = subprocess.run(["git", "-C", str(REPO_ROOT), "status", "--porcelain", "--", ".",
                                ":(exclude)experiments/summary",
                                ":(exclude)experiments/summary_sorter"],
                               capture_output=True, text=True, check=True).stdout.strip()
        return out + ("-dirty" if dirty else "")
    except (OSError, subprocess.CalledProcessError):
        return "unknown"


class SprayView:
    """Turns edges into drawable spray bands, using the nominal plant model (no jitter)."""

    def __init__(self, cfg: dict[str, Any]) -> None:
        self.modes: list[str] = list(cfg["boom"]["banks"])
        self.offsets = nozzle_offsets_m(cfg)
        self.band = float(cfg["boom"]["band_m"])
        self.x_boom = float(cfg["boom"]["x_boom_m"])
        self.lag_open = float(cfg["plant"]["lag_open_s"]) * 1e6
        self.lag_close = float(cfg["plant"]["lag_close_s"]) * 1e6
        self.tau = float(cfg["plant"]["drift_tau_s"])
        self.open: dict[tuple[int, int], float] = {}
        self.done: list[tuple[int, int, float, float]] = []  # bank, nozzle, t_on, t_off
        self.poses: list[tuple[float, ...]] = []  # t, n, e, vn, ve, yaw

    def add_pose(self, s: Sample) -> None:
        self.poses.append((s.t_us, s.n, s.e, s.vn, s.ve, s.yaw))

    def add_edge(self, e: proto.Edge) -> None:
        key = (e.bank, e.nozzle)
        if e.state == 1:
            self.open.setdefault(key, float(e.px4_us_est))
        elif key in self.open:
            self.done.append((e.bank, e.nozzle, self.open.pop(key), float(e.px4_us_est)))

    def segments(self) -> dict[str, list[tuple[float, float, float, float]]]:
        out: dict[str, list[tuple[float, float, float, float]]] = {m: [] for m in self.modes}
        if len(self.poses) < 2:
            return out
        p = np.array(self.poses)
        t_last = p[-1, 0]
        yaw = np.unwrap(p[:, 5])
        intervals = self.done + [(b, k, t0, t_last) for (b, k), t0 in self.open.items()]
        for bank, nozzle, t_on, t_off in intervals:
            if bank >= len(self.modes):
                continue
            ta = t_on + self.lag_open
            tb = min(t_off + self.lag_close, t_last)
            if tb <= ta:
                continue
            # mode stripes sit side by side inside the nozzle band so all three stay visible
            y = self.offsets[nozzle] + (bank - (len(self.modes) - 1) / 2.0) * self.band / 3.0
            pts = []
            for t in (ta, tb):
                n, e, vn, ve, ps = (np.interp(t, p[:, 0], col) for col in
                                    (p[:, 1], p[:, 2], p[:, 3], p[:, 4], yaw))
                c, s = math.cos(ps), math.sin(ps)
                pts += [n + c * self.x_boom - s * y + vn * self.tau,
                        e + s * self.x_boom + c * y + ve * self.tau]
            out[self.modes[bank]].append((pts[0], pts[1], pts[2], pts[3]))
        return out


def run(args: argparse.Namespace) -> None:
    cfg = load_config(args.config)
    net = cfg["network"]
    run_dir = Path(args.run_dir)
    run_dir.mkdir(parents=True, exist_ok=True)
    field_name = args.field or cfg["run"]["field"]
    tags = dict(t.split("=", 1) for t in args.tag)
    run_info = {
        "run_id": run_dir.name, "run_num": args.run_id, "profile": args.profile,
        "field": field_name, "seed": args.seed, "tags": tags, "git": git_commit(),
        "started_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "target": args.target, "config": cfg,
    }
    (run_dir / "run.yaml").write_text(yaml.safe_dump(run_info, sort_keys=False), encoding="utf-8")

    link = TeeLink(int(net["tee_recorder_port"]), int(net["relay_port"]), truth=truth_stream(cfg))
    spot = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    spot.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 1 << 20)
    spot.bind(("0.0.0.0", int(net["host_spot_port"])))

    truth_log = CsvLog(run_dir / "truth.csv", POSE_COLUMNS)
    est_log = CsvLog(run_dir / "est.csv", POSE_COLUMNS)
    edge_log = CsvLog(run_dir / "edges.csv", EDGE_COLUMNS)
    status_log = CsvLog(run_dir / "status.csv", ("host_rx_ns", *proto.STATUS_FIELDS))
    clock_log = CsvLog(run_dir / "clock.csv", ("host_rx_ns", "px4_us", "sent"))

    field: Field | None = None
    cam: Camera | None = None
    use_viz = args.rerun_connect is not None or args.rerun_save or args.rerun_serve
    if use_viz:
        field = load_field(field_name)
        cam = Camera(cfg, field)
        viz.init("spoton", recording_id=run_dir.name, connect=args.rerun_connect,
                 save=(run_dir / "recorder.rrd") if args.rerun_save else None,
                 serve=args.rerun_serve)
        viz.log_map(field.ortho, field.truth,
                    float((cfg.get("viz") or {}).get("map_res_m", viz.MAP_RES_M)))
        field.ortho = np.zeros((1, 1, 3), np.uint8)  # the full image is no longer needed
    else:
        load_truth(field_name)  # fail early if the field does not exist

    spray = SprayView(cfg)
    track_n: list[float] = []
    track_e: list[float] = []
    hover_diff: list[tuple[float, float]] = []
    last_status: dict[str, Any] = {}
    n_edges = n_status = n_bad = 0
    stop = False

    def on_signal(_sig: int, _frame: Any) -> None:
        nonlocal stop
        stop = True

    signal.signal(signal.SIGTERM, on_signal)
    signal.signal(signal.SIGINT, on_signal)

    t_start = time.monotonic()
    next_request = next_viz = next_flush = t_start
    print(f"recorder: {run_dir}", flush=True)

    while not stop:
        try:
            ready, _, _ = select.select([link, spot], [], [], 0.05)
        except InterruptedError:
            continue
        now = time.monotonic()

        if now >= next_request:
            next_request = now + 5.0
            for name, hz in cfg["px4"]["rates_hz"].items():
                link.request_rate(name, float(hz))

        if link in ready:
            new_est, new_truth = link.poll()
            for pair in link.clock_pairs:
                clock_log.row(pair)
            link.clock_pairs.clear()
            for s in new_est:
                est_log.row(s.row())
            for s in new_truth:
                truth_log.row(s.row())
                spray.add_pose(s)
                # hover = airborne and nearly still: compare truth with the estimate there
                if -s.d > 1.0 and math.hypot(s.vn, s.ve) < 0.15:
                    est = link.est_at(s.t_us)
                    if est is not None and abs(est.t_us - s.t_us) < 50000:
                        hover_diff.append((s.n - est.n, s.e - est.e))
            if not link.truth:
                for s in new_est:  # no ground truth stream: draw with the estimate
                    spray.add_pose(s)

        if spot in ready:
            while True:
                try:
                    data = spot.recv(65535, socket.MSG_DONTWAIT)
                except BlockingIOError:
                    break
                rx_ns = steady_ns()
                hdr = proto.parse_hdr(data)
                if hdr is None:
                    n_bad += 1
                elif hdr.type == proto.EDGE:
                    for e in proto.parse_edges(data):
                        n_edges += 1
                        edge_log.row((e.qnx_ns, e.px4_us_est, e.window_id,
                                      round(e.planned_s_m, 4), round(e.u_n, 5), round(e.u_e, 5),
                                      e.bank, e.nozzle, e.state, e.cause, rx_ns))
                        spray.add_edge(e)
                elif hdr.type == proto.STATUS:
                    st = proto.parse_status(data)
                    if st is not None:
                        n_status += 1
                        last_status = st
                        status_log.row((rx_ns, *(st[k] for k in proto.STATUS_FIELDS)))

        if now >= next_flush:
            next_flush = now + 1.0
            for log in (truth_log, est_log, edge_log, status_log, clock_log):
                log.flush()

        if use_viz and now >= next_viz:
            next_viz = now + VIZ_DT_S
            pose = link.truth or link.est
            if pose is not None and cam is not None:
                track_n.append(pose.n)
                track_e.append(pose.e)
                speed = math.hypot(pose.vn, pose.ve)
                viz.log_vehicle(pose.t_us, track_n, track_e,
                                cam.footprint_corners(Pose(pose.n, pose.e, pose.yaw)), speed)
                for mode, segs in spray.segments().items():
                    viz.log_spray(pose.t_us, mode, segs, spray.band / 3.0 * 0.85)
                viz.log_status(pose.t_us, status_markdown(last_status, speed, n_edges))

    for log in (truth_log, est_log, edge_log, status_log, clock_log):
        log.close()
    elapsed = max(1e-6, time.monotonic() - t_start)
    summary: dict[str, Any] = {
        "seconds": round(elapsed, 1),
        "mavlink_counts": dict(link.counts),
        "rate_hz": {k: round(link.counts[k] / elapsed, 1)
                    for k in ("LOCAL_POSITION_NED", "ATTITUDE", "HIL_STATE_QUATERNION", "ODOMETRY")
                    if link.counts[k]},
        "edges": n_edges, "status": n_status, "bad_spot_datagrams": n_bad,
        "origin": link.origin, "origin_source": link.origin_source,
        "origin_changes": link.origin_changes,
    }
    if hover_diff:
        d = np.array(hover_diff)
        summary["hover_truth_minus_est_m"] = {
            "samples": len(d),
            "mean_n": round(float(d[:, 0].mean()), 4), "mean_e": round(float(d[:, 1].mean()), 4),
            "std_n": round(float(d[:, 0].std()), 4), "std_e": round(float(d[:, 1].std()), 4),
            "max_abs": round(float(np.abs(d).max()), 4),
        }
    (run_dir / "recorder.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(f"recorder: {n_edges} edges, {n_status} status, rates {summary['rate_hz']}", flush=True)


def status_markdown(st: dict[str, Any], speed: float, n_edges: int) -> str:
    if not st:
        return "## SpotOn\n\nwaiting for STATUS from the QNX guest ..."
    failsafe = proto.FAILSAFE_NAMES[int(st["failsafe"])] if int(st["failsafe"]) < 4 else "?"
    fallback = "blanket" if int(st["fallback"]) == proto.FALLBACK_BLANKET else "stop"
    return (
        f"## SpotOn\n\n"
        f"| | |\n|---|---|\n"
        f"| failsafe | **{failsafe}** |\n"
        f"| fallback | {fallback} |\n"
        f"| speed | {speed:.1f} m/s |\n"
        f"| telemetry age | {st['tel_age_ms']:.0f} ms |\n"
        f"| detector heartbeat age | {min(st['hb_age_ms'], 99999):.0f} ms |\n"
        f"| active windows | {int(st['windows_active'])} |\n"
        f"| late / missed windows | {int(st['windows_late'])} / {int(st['windows_missed'])} |\n"
        f"| executor overruns | {int(st['overruns'])} |\n"
        f"| detections dropped | {int(st['det_dropped'])} |\n"
        f"| boom restarts | {int(st['boom_restarts'])} |\n"
        f"| valve edges | {n_edges} |\n\n"
        f"green = full, orange = distance, red = time"
    )


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--config", default=None)
    ap.add_argument("--run-dir", required=True)
    ap.add_argument("--run-id", type=int, default=0, help="numeric run id used on the wire")
    ap.add_argument("--profile", default="")
    ap.add_argument("--field", default=None)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--target", default="qnx", help="what ran the scheduler: qnx | refsched")
    ap.add_argument("--tag", action="append", default=[], metavar="KEY=VALUE")
    ap.add_argument("--rerun-connect", nargs="?", const="", default=None, metavar="URL",
                    help="stream to a running Rerun viewer")
    ap.add_argument("--rerun-save", action="store_true", help="write recorder.rrd in the run dir")
    ap.add_argument("--rerun-serve", action="store_true", help="serve a web viewer on :9090")
    run(ap.parse_args())


if __name__ == "__main__":
    main()
