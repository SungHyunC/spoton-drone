"""Export recorded drone flights as data for the video's 3D replays.

Everything comes from the run directory and the repository's own evaluator
(host/spoton/evaluator.py), as in tools/export_sorter.py, so the replays draw what the
metrics were computed from:
  - the vehicle's true path (truth.csv, PX4's ground truth),
  - the crops and weeds of the field (data/fields/<field>/truth.json),
  - the detections (det.csv),
  - the valves' open intervals with the assumed lag and jitter (Evaluator.intervals) and
    where their spray landed (Evaluator.landing: the nozzle's place plus the drift with
    the vehicle's velocity),
  - per weed and per bank: covered or not (the evaluator's 90 % coverage rule),
  - the failsafe state that the guest reported (status.csv),
  - the guest's terminal as captured during the flight (scripts/demo_scene_guest.sh).

Guest times go to the PX4 clock with the median offset between the two clocks over the
run's edges.csv, as in the first draft of the video: a line is shown when the replay
reaches the time it carries. A line without a time (a message of the follower itself) is
put 10 ms before the next line that has one. Times in the output are PX4 seconds, the
px4_time timeline of the run's Rerun recordings.

Run it from the repository root with the repository's Python environment:
  PYTHONPATH=host python video/tools/export_drone.py RUN_DIR \
      --guest video/material/guest_run.txt --clip drone:63.708333:79.208333 \
      --var DRONE_RUN --out video/film/assets/data/drone_run.js
The film's two calls are in video/README.md.
"""

from __future__ import annotations

import argparse
import json
import re
import statistics
from pathlib import Path

import numpy as np

from spoton import proto
from spoton.evaluator import Evaluator
from spoton.traj import read_csv_dicts

STAMP = re.compile(r"^(\d+\.\d+) bank ")
SEEN_S = 5.0   # how long before a pass a detection still announces it, s


def rnd(x: float, nd: int = 4) -> float:
    return round(float(x), nd)


def guest_offset(run_dir: Path) -> float:
    """The guest's clock minus PX4's, seconds: the median over the run's valve edges."""
    rows = read_csv_dicts(run_dir / "edges.csv")
    return statistics.median(e["qnx_ns"] / 1e9 - e["px4_us_est"] / 1e6 for e in rows)


def terminal(path: Path, offset: float) -> dict[str, list]:
    """The captured terminal: the lines printed before the edge stream, then [t, line]."""
    lines = [ln.rstrip() for ln in
             path.read_text(encoding="utf-8", errors="replace").splitlines()]
    stamps = [float(m.group(1)) - offset if (m := STAMP.match(ln)) else None for ln in lines]
    first = next(i for i, s in enumerate(stamps) if s is not None)
    timed: list[list] = []
    for i in range(first, len(lines)):
        t = stamps[i]
        if t is None:   # a message of the follower itself: just before what follows
            nxt = next((s for s in stamps[i + 1:] if s is not None), None)
            prv = next((s for s in reversed(stamps[:i]) if s is not None), None)
            t = nxt - 0.010 if nxt is not None else prv
            if prv is not None:
                t = max(t, prv)
        timed.append([rnd(t, 4), lines[i]])
    return {"head": lines[:first], "lines": timed}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("run_dir")
    ap.add_argument("--guest", required=True, help="the terminal captured during the flight")
    ap.add_argument("--clip", action="append", required=True,
                    help="NAME:T0:T1, PX4 seconds of a stretch the film shows (repeatable)")
    ap.add_argument("--var", required=True, help="the window variable the film reads")
    ap.add_argument("--out", required=True)
    ap.add_argument("--pre", type=float, default=4.0, help="path seconds kept before a clip")
    ap.add_argument("--post", type=float, default=4.0, help="path seconds kept after a clip")
    args = ap.parse_args()
    run_dir = Path(args.run_dir)

    clips: dict[str, list[float]] = {}
    for c in args.clip:
        name, a, b = c.split(":")
        clips[name] = [float(a), float(b)]
    t_lo = min(a for a, _ in clips.values()) - args.pre
    t_hi = max(b for _, b in clips.values()) + args.post

    ev = Evaluator(run_dir)
    metrics = ev.evaluate()
    cfg = ev.cfg
    modes = list(cfg["boom"]["banks"])
    thr = float(ev.plant["hit_threshold"])
    truth = ev.truth_field

    # the true path at 50 Hz (heading unwrapped, height up)
    t = np.arange(max(ev.traj.t0, t_lo * 1e6), min(ev.traj.t1, t_hi * 1e6), 20000.0)
    p = ev.traj.at(t)
    up = -np.interp(t, ev.traj.t, ev.traj.rows[:, 3])
    traj = {"t": [rnd(x / 1e6, 3) for x in t],
            "n": [rnd(x) for x in p["n"]], "e": [rnd(x) for x in p["e"]],
            "up": [rnd(x, 3) for x in up],
            "vn": [rnd(x, 3) for x in p["vn"]], "ve": [rnd(x, 3) for x in p["ve"]],
            "yaw": [rnd(x, 4) for x in p["yaw"]]}

    # when the boom passes a weed: each time its centre is within the boom's reach and level
    # with the boom (the along-track distance changes sign) while the vehicle moves
    tt = np.arange(ev.traj.t0, ev.traj.t1, 5000.0)
    pp = ev.traj.at(tt)
    c_, s_ = np.cos(pp["yaw"]), np.sin(pp["yaw"])
    reach = ev.band * len(ev.offsets) / 2.0
    moving = np.hypot(pp["vn"], pp["ve"]) > 0.5

    def pass_times(n: float, e: float) -> list[float]:
        dn, de = n - (pp["n"] + c_ * ev.x_boom), e - (pp["e"] + s_ * ev.x_boom)
        along = c_ * dn + s_ * de
        across = -s_ * dn + c_ * de
        cross = np.flatnonzero((np.sign(along[:-1]) != np.sign(along[1:]))
                               & (np.abs(across[:-1]) <= reach) & moving[:-1])
        return [float(tt[i + 1]) / 1e6 for i in cross]

    dets = read_csv_dicts(run_dir / "det.csv")
    weeds = []
    for w in truth["weeds"]:
        cover = {m: rnd(ev.disc_coverage(ev.masks[m], w["n"], w["e"], w["r"]), 3) for m in modes}
        seen = sorted(d["capture_px4_us"] / 1e6 for d in dets
                      if abs(d["n"] - w["n"]) < 0.05 and abs(d["e"] - w["e"]) < 0.05)
        # each pass with the first detection of the weed in the SEEN_S before it (the camera
        # looks ahead of the boom), or None when the detector did not report it then
        passes = []
        for tp in pass_times(w["n"], w["e"]):
            before = [x for x in seen if tp - SEEN_S <= x <= tp]
            passes.append([rnd(before[0], 3) if before else None, rnd(tp, 3)])
        weeds.append({"id": w["id"], "n": w["n"], "e": w["e"], "r": w["r"], "cover": cover,
                      "hit": {m: bool(c >= thr) for m, c in cover.items()},
                      "passes": passes})
    crops = [[rnd(c["n"], 3), rnd(c["e"], 3), rnd(c["r"], 3)] for c in truth["crops"]]

    # every interval that sprayed before the last clip ends: what is on the ground by then
    strips = []
    for iv in ev.intervals:
        if iv.t_off_eff_us <= iv.t_on_eff_us or iv.t_on_eff_us > t_hi * 1e6:
            continue
        n, e, bn, be = ev.landing(np.array([iv.t_on_eff_us, iv.t_off_eff_us]), iv.nozzle)
        strips.append({"bank": iv.bank, "nozzle": iv.nozzle,
                       "t_on": rnd(iv.t_on_eff_us / 1e6), "t_off": rnd(iv.t_off_eff_us / 1e6),
                       "n_on": rnd(n[0]), "e_on": rnd(e[0]), "n_off": rnd(n[1]), "e_off": rnd(e[1]),
                       "axis": [rnd(bn[0], 3), rnd(be[0], 3)],   # the boom's +y on the ground
                       "cause_on": proto.CAUSE_NAMES[iv.cause_on],
                       "cause_off": proto.CAUSE_NAMES[iv.cause_off]})

    det_out = [{"t": rnd(d["capture_px4_us"] / 1e6, 3), "n": d["n"], "e": d["e"], "r": d["r"]}
               for d in dets if d["capture_px4_us"] <= t_hi * 1e6]

    # the guest's failsafe state, on the PX4 clock
    off = guest_offset(run_dir)
    failsafe: list[list] = []
    for row in read_csv_dicts(run_dir / "status.csv"):
        name = proto.FAILSAFE_NAMES[int(row["failsafe"])]
        if not failsafe or failsafe[-1][1] != name:
            failsafe.append([rnd(row["qnx_ns"] / 1e9 - off, 3), name])

    out = {
        "run_id": metrics["run_id"], "profile": metrics["profile"], "field": metrics["field"],
        "git": ev.run.get("git"), "target": ev.run.get("target"), "modes": modes,
        "clips": clips, "guest_minus_px4_s": rnd(off, 6),
        "geometry": {"offsets": [rnd(o) for o in ev.offsets], "band": ev.band,
                     "x_boom": ev.x_boom, "lanes_e": [float(v) for v in truth["lanes_e_m"]],
                     "bounds": truth["bounds"],
                     "camera_ahead": float(cfg["camera"]["ahead_m"]),
                     "camera_footprint": [float(x) for x in cfg["camera"]["footprint_m"]]},
        "plant": {k: float(ev.plant[k]) for k in
                  ("lag_open_s", "lag_close_s", "jitter_s", "drift_tau_s", "hit_threshold")},
        "traj": traj, "weeds": weeds, "crops": crops, "strips": strips, "dets": det_out,
        "failsafe": failsafe, "term": terminal(Path(args.guest), off),
    }
    text = json.dumps(out, separators=(",", ":"))
    Path(args.out).write_text(f"window.{args.var} = {text};\n", encoding="utf-8", newline="\n")

    # what each clip shows, for checking the picture and the captions
    print(f"run {out['run_id']} ({out['git']}, {out['target']}), guest - px4 {off:.6f} s")
    for name, (a, b) in clips.items():
        passed = sorted(((tp, w) for w in weeds for _, tp in w["passes"] if a <= tp <= b),
                        key=lambda x: x[0])
        n_strips = sum(1 for s in strips if a <= s["t_on"] <= b)
        print(f"  {name} {a:.3f}..{b:.3f} s: {len(passed)} weeds passed, {n_strips} intervals open")
        for tp, w in passed:
            print(f"    weed {w['id']:3d} at {tp:.2f} s  "
                  + "  ".join(f"{m} {'hit ' if w['hit'][m] else 'MISS'} {w['cover'][m]:.2f}"
                              for m in modes))
    print(f"failsafe changes: {failsafe}")
    print(f"strips {len(strips)}, detections {len(det_out)}, terminal lines "
          f"{len(out['term']['lines'])}, {len(text) / 1024:.0f} KB")


if __name__ == "__main__":
    main()
