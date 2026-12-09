"""Export one recorded sorter run as data for the video's belt animation.

Everything comes from the run directory and the repository's own evaluator
(host/spoton/evaluator.py), so the animation draws what the metrics were computed from:
  - the belt's true travel (truth.csv: the belt simulator's odometry),
  - the items on the belt (data/fields/<field>/truth.json),
  - the detections (det.csv),
  - every valve edge the QNX guest reported (edges.csv), put on the PX4 clock the way
    the evaluator does it, and the jets' open intervals with the assumed valve lag and
    jitter (Evaluator.intervals),
  - per defect and per bank: covered or not (the evaluator's 90 % coverage rule).

Run it from the repository root with the repository's Python environment:
  PYTHONPATH=host python video/tools/export_sorter.py RUN_DIR --out run.json
with RUN_DIR = experiments/runs_sorter/S3-stop2-s2 for the film. The film loads the result
as video/film/assets/data/sorter_run.js: the same JSON with `window.SORTER_RUN = ` before
it and `;` after it.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np

from spoton import proto
from spoton.evaluator import Evaluator
from spoton.traj import read_csv_dicts


def edge_line(e: dict[str, float]) -> str:
    """The line qnx/tools/boomctl.c prints for one edge (`boomctl events`)."""
    ns = int(e["qnx_ns"])
    cause = int(e["cause"])
    name = proto.CAUSE_NAMES[cause] if 0 <= cause < len(proto.CAUSE_NAMES) else "?"
    return (f"{ns // 1_000_000_000}.{ns % 1_000_000_000 // 1000:06d} bank {int(e['bank'])} "
            f"nozzle {int(e['nozzle'])} {'ON ' if int(e['state']) else 'OFF'} cause {name} "
            f"window {int(e['window_id'])} s {float(e['planned_s_m']):.3f}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("run_dir")
    ap.add_argument("--out", required=True)
    ap.add_argument("--pre", type=float, default=3.0, help="seconds shown before the belt slows")
    ap.add_argument("--post", type=float, default=2.0, help="seconds shown after it is back up")
    args = ap.parse_args()
    run_dir = Path(args.run_dir)

    ev = Evaluator(run_dir)
    metrics = ev.evaluate()
    cfg = ev.cfg
    modes = list(cfg["boom"]["banks"])
    tau = float(ev.plant["drift_tau_s"])

    # the belt's travel at 100 Hz on the PX4 clock
    t = np.arange(ev.traj.t0, ev.traj.t1, 10000.0)
    p = ev.traj.at(t)
    v = np.hypot(p["vn"], p["ve"])
    bar_n = p["n"] + ev.x_boom
    land_n = bar_n + p["vn"] * tau

    # the stop: the first stretch of more than 0.5 s below 2 cm/s after the belt was up to speed
    up = np.flatnonzero(v > 0.9 * float(np.max(v)))
    if len(up) == 0:
        raise SystemExit("the belt never got up to speed")
    still = (v < 0.02) & (np.arange(len(t)) > up[0])
    runs: list[tuple[int, int]] = []
    i = 0
    while i < len(t):
        if still[i]:
            j = i
            while j + 1 < len(t) and still[j + 1]:
                j += 1
            if (t[j] - t[i]) > 0.5e6:
                runs.append((i, j))
            i = j + 1
        else:
            i += 1
    if not runs:
        raise SystemExit("no stop in this run")
    s0, s1 = runs[0]
    v_run = float(np.median(v[up]))
    k = s0
    while k > 0 and v[k - 1] < 0.99 * v_run:
        k -= 1
    t_slow = float(t[k])
    k = s1
    while k + 1 < len(t) and v[k + 1] < 0.99 * v_run:
        k += 1
    t_back = float(t[min(k + 1, len(t) - 1)])
    t_a = t_slow - args.pre * 1e6
    t_b = t_back + args.post * 1e6

    def rel(us: float) -> float:
        return round((us - t_a) / 1e6, 4)

    def land_at(us: float) -> float:
        return float(np.interp(us, t, land_n))

    # monotone version of the landing coordinate, to find when it reaches a given n
    land_mono = np.maximum.accumulate(land_n)

    def pass_time(n: float) -> float | None:
        i = int(np.searchsorted(land_mono, n))
        if i <= 0 or i >= len(t):
            return None
        n0, n1 = land_mono[i - 1], land_mono[i]
        f = 0.0 if n1 == n0 else (n - n0) / (n1 - n0)
        return float(t[i - 1] + f * (t[i] - t[i - 1]))

    sel = (t >= t_a - 1e6) & (t <= t_b + 1e6)
    n_lo = float(bar_n[sel].min()) - 2.0
    n_hi = float(bar_n[sel].max()) + 4.5

    thr = float(ev.plant["hit_threshold"])
    truth = ev.truth_field
    dets = read_csv_dicts(run_dir / "det.csv")

    items = []
    for kind, lst in (("defect", truth["weeds"]), ("good", truth["crops"])):
        for w in lst:
            if not (n_lo <= w["n"] <= n_hi):
                continue
            it = {"id": w["id"], "kind": kind, "n": w["n"], "e": w["e"], "r": w["r"]}
            if kind == "defect":
                cover = {m: round(ev.disc_coverage(ev.masks[m], w["n"], w["e"], w["r"]), 3)
                         for m in modes}
                it["cover"] = cover
                it["hit"] = {m: bool(c >= thr) for m, c in cover.items()}
                tp = pass_time(w["n"])
                it["t_pass"] = rel(tp) if tp is not None else None
                seen = [d for d in dets if abs(d["n"] - w["n"]) < 0.03 and abs(d["e"] - w["e"]) < 0.03]
                it["t_seen"] = rel(min(d["capture_px4_us"] for d in seen)) if seen else None
            items.append(it)

    strips = []
    for iv in ev.intervals:
        if iv.t_off_eff_us <= iv.t_on_eff_us:
            continue
        if iv.t_off_eff_us < t_a - 2e6 or iv.t_on_eff_us > t_b + 1e6:
            continue
        n_on = land_at(iv.t_on_eff_us)
        n_off = land_at(iv.t_off_eff_us)
        strips.append({"bank": iv.bank, "mode": modes[iv.bank], "nozzle": iv.nozzle,
                       "e": round(float(ev.offsets[iv.nozzle]), 4),
                       "t_on": rel(iv.t_on_eff_us), "t_off": rel(iv.t_off_eff_us),
                       "n_on": round(n_on, 4), "n_off": round(n_off, 4),
                       "cause_on": proto.CAUSE_NAMES[iv.cause_on],
                       "cause_off": proto.CAUSE_NAMES[iv.cause_off]})

    det_out = [{"t": rel(d["capture_px4_us"]), "n": d["n"], "e": d["e"], "r": d["r"]}
               for d in dets if t_a - 1e6 <= d["capture_px4_us"] <= t_b + 1e6]

    # the edge stream as the guest printed it, on the PX4 clock (the evaluator's retiming)
    edges = read_csv_dicts(run_dir / "edges.csv")
    unique: dict[tuple[float, int, int, int], dict[str, float]] = {}
    for e in edges:
        unique.setdefault((e["qnx_ns"], int(e["bank"]), int(e["nozzle"]), int(e["state"])), e)
    edges = list(unique.values())
    status = read_csv_dicts(run_dir / "status.csv")
    t_first = min((r["qnx_ns"] for r in status), default=0.0) - 1e9
    edges = [e for e in edges if e["qnx_ns"] >= t_first]
    ev.retime_edges(edges)
    edges.sort(key=lambda e: (e["px4_us_est"], e["qnx_ns"]))
    edge_out = [{"t": rel(e["px4_us_est"]), "bank": int(e["bank"]), "state": int(e["state"]),
                 "cause": proto.CAUSE_NAMES[int(e["cause"])], "line": edge_line(e)}
                for e in edges if t_a - 6e6 <= e["px4_us_est"] <= t_b + 1e6]

    step = 2   # 50 Hz is plenty for the picture
    traj = {"t": [rel(x) for x in t[sel][::step]],
            "bar_n": [round(float(x), 5) for x in bar_n[sel][::step]],
            "land_n": [round(float(x), 5) for x in land_n[sel][::step]],
            "v": [round(float(x), 4) for x in v[sel][::step]]}

    out = {
        "run_id": metrics["run_id"], "profile": metrics["profile"], "field": metrics["field"],
        "git": ev.run.get("git"), "target": ev.run.get("target"),
        "modes": modes,
        "window": {"t_slow": rel(t_slow), "t_stop": rel(float(t[s0])), "t_go": rel(float(t[s1])),
                   "t_back": rel(t_back), "length": rel(t_b), "v_run": round(v_run, 3)},
        "geometry": {"offsets": [round(float(o), 4) for o in ev.offsets], "band": ev.band,
                     "belt_e": [float(x) for x in truth["bounds"]["e_range_m"]],
                     "camera_ahead": float(cfg["camera"]["ahead_m"]),
                     "camera_footprint": [float(x) for x in cfg["camera"]["footprint_m"]]},
        "plant": {"lag_open_s": float(ev.plant["lag_open_s"]),
                  "lag_close_s": float(ev.plant["lag_close_s"]),
                  "jitter_s": float(ev.plant["jitter_s"]), "hit_threshold": thr},
        "run_hits": {m: [metrics["banks"][m]["hits"], metrics["banks"][m]["weeds"]] for m in modes},
        "traj": traj, "items": items, "strips": strips, "dets": det_out, "edges": edge_out,
    }
    Path(args.out).write_text(json.dumps(out, separators=(",", ":")), encoding="utf-8")

    # what the stretch shows, for writing the captions
    print(f"run {out['run_id']} ({out['git']}), window {out['window']}")
    shown = [it for it in items if it["kind"] == "defect" and it["t_pass"] is not None
             and 0.0 <= it["t_pass"] <= out["window"]["length"]]
    print(f"defects passing the jets in the stretch: {len(shown)}")
    for it in shown:
        print(f"  defect {it['id']:3d} seen {it['t_seen']} passes {it['t_pass']:.2f}  "
              + "  ".join(f"{m} {'hit ' if it['hit'][m] else 'MISS'} {it['cover'][m]:.2f}"
                          for m in modes))
    for m in modes:
        print(m, "run:", out["run_hits"][m])
    print(f"strips {len(strips)}, detections {len(det_out)}, edge lines {len(edge_out)}")


if __name__ == "__main__":
    main()
