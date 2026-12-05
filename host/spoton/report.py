"""Summarise experiment runs: tables (Markdown, JSON) and charts (PNG).

Reads metrics.json of every run in experiments/runs/ that carries an experiment tag
(written by scripts/run_experiments.py) and writes experiments/summary/:

  summary.json       all groups and numbers
  summary.md         tables ready to paste into the README, the edge error of mode full
                     taken apart, and the targets of the specification against the results
  hit_rate.png       hit rate by speed profile and trigger mode (E1-E3)
  center_err.png     strip centre error p95 by profile and mode (E1-E3)
  faults.png         full-mode hit rate in the fault experiments (E4-E10)

Only SpotOn's own metrics appear here (docs/SPEC.md section 10.4).

Usage: python -m spoton.report [--runs-dir DIR] [--out DIR]
"""

from __future__ import annotations

import argparse
import json
from collections import defaultdict
from pathlib import Path
from typing import Any

import numpy as np

from .config import REPO_ROOT

MODES = ("full", "distance", "time")
WATCHDOG_CHECK_MS = 10.0    # how often the valve driver looks at its watchdog (qnx/boom/boom.c)
MODE_LABEL = {"full": "full (SpotOn)", "distance": "distance, fixed lead",
              "time": "time, set at detection"}
PROFILE_ORDER = ("const3", "const5", "const7", "step7to3", "step3to7", "ramp3to7")
COLORS = {"full": "#1b7f5c", "distance": "#c9892b", "time": "#8a8f98"}


def load_runs(runs_dir: Path) -> list[dict[str, Any]]:
    runs = []
    for path in sorted(runs_dir.glob("*/metrics.json")):
        m = json.loads(path.read_text(encoding="utf-8"))
        tags = m.get("tags") or {}
        if "exp" not in tags:
            continue
        m["_name"] = path.parent.name
        runs.append(m)
    return runs


def stat(values: list[float | None]) -> dict[str, Any] | None:
    v = [float(x) for x in values if x is not None]
    if not v:
        return None
    return {"mean": round(float(np.mean(v)), 4), "min": round(min(v), 4), "max": round(max(v), 4)}


def edge_p95(bank: dict[str, Any], frame: str = "") -> float | None:
    """The larger of the on-edge and the off-edge p95 of one bank of one run, in cm.
    frame "" is the true trajectory, "_est" the autopilot's estimate (evaluator.edge_errors)."""
    v = [(bank.get(f"edge_err_{edge}{frame}_cm") or {}).get("p95_abs") for edge in ("on", "off")]
    v = [x for x in v if x is not None]
    return max(v) if v else None


def summarise(runs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    groups: dict[tuple[str, str, str], list[dict[str, Any]]] = defaultdict(list)
    for m in runs:
        tags = m["tags"]
        groups[(tags["exp"], tags.get("variant", "base"), m["profile"])].append(m)

    def order(key: tuple[str, str, str]) -> tuple[int, str, int]:
        prof = PROFILE_ORDER.index(key[2]) if key[2] in PROFILE_ORDER else 99
        return (int(key[0][1:]), key[1], prof)

    out = []
    for key in sorted(groups, key=order):
        ms = groups[key]
        g: dict[str, Any] = {"exp": key[0], "variant": key[1], "profile": key[2], "runs": len(ms),
                             "run_names": [m["_name"] for m in ms],
                             "targets": sorted({str(m.get("target")) for m in ms}), "modes": {}}
        for mode in MODES:
            banks = [m["banks"][mode] for m in ms if mode in m["banks"]]
            if not banks:
                continue
            g["modes"][mode] = {
                "hit_rate": stat([b["hit_rate"] for b in banks]),
                "edge_p95_cm": stat([edge_p95(b) for b in banks]),
                "edge_est_p95_cm": stat([edge_p95(b, "_est") for b in banks]),
                "edge_on_mean_cm": stat([b["edge_err_on_cm"]["mean"] for b in banks]),
                "center_p95_cm": stat([b["center_err_cm"]["p95_abs"] for b in banks]),
                "liters": stat([b["liters"] for b in banks]),
                "savings_vs_blanket": stat([b["savings_vs_blanket"] for b in banks]),
                "crop_hits": stat([b["crop_hits"] for b in banks]),
                "unplanned_spray_m": stat([b["unplanned_spray_m"] for b in banks]),
                "stuck_open_ms": stat([b["stuck_open_ms"] for b in banks]),
                "missed_weeds": stat([len(b["missed_weed_ids"]) for b in banks]),
            }
        selfs = [m.get("self", {}) for m in ms]
        timing = [m.get("timing", {}) for m in ms]
        # Runs on the guest in which the test bed's clocks were not what it promises: the
        # check before the flight (spoton.clockcheck, the scheduler's clock) or the check
        # of the recording (evaluator.clock_quality, the autopilot's clock) did not pass.
        g["clock_check_failed"] = [
            m["_name"] for m, t in zip(ms, timing, strict=True)
            if m.get("target") == "qnx" and not (
                (t.get("clock_check") or {}).get("ok", False)
                and (t.get("clocks") or {}).get("ok", False))]
        # The simulated autopilot's clock in each recording (a host-side quantity).
        g["clocks"] = {
            "px4_rate_ppm": [((t.get("clocks") or {}).get("px4") or {}).get("rate_ppm")
                             for t in timing],
            "px4_wander_ms": [((t.get("clocks") or {}).get("px4") or {}).get("wander_ms")
                              for t in timing],
        }
        # Runs in which the camera and the evaluation did not place the true pose in one
        # frame (evaluator.truth_frame), and how far apart the two frames were in each run.
        frames = [m.get("truth_frame") or {} for m in ms]
        g["frame_check_failed"] = [m["_name"] for m, f in zip(ms, frames, strict=True)
                                   if f.get("ok") is False]
        g["frames"] = {"offset_cm": [max(abs(f["north_cm"]), abs(f["east_cm"])) for f in frames
                                     if f.get("north_cm") is not None],
                       "limit_cm": [f["limit_cm"] for f in frames if "limit_cm" in f],
                       "no_verdict": [m["_name"] for m, f in zip(ms, frames, strict=True)
                                      if f.get("ok") is None]}
        # Mode full: the commands against the plan, by the planner's own model.
        g["cmd_vs_plan_p95_cm"] = stat([(t.get("full_cmd_vs_plan_cm") or {}).get("p95_abs")
                                        for t in timing])
        g["valve_jitter_ms"] = sorted({round(float(m["plant_assumptions"]["jitter_s"]) * 1e3, 3)
                                       for m in ms if "plant_assumptions" in m})
        fs: dict[str, list[float]] = defaultdict(list)
        for s in selfs:
            for name, value in (s.get("failsafe_ms") or {}).items():
                fs[name].append(value)
        g["self"] = {
            "overruns_max": max((s.get("overruns", 0) for s in selfs), default=0),
            "det_dropped_max": max((s.get("det_dropped", 0) for s in selfs), default=0),
            "det_bad_max": max((s.get("det_bad", 0) for s in selfs), default=0),
            "windows_missed_max": max((s.get("windows_missed", 0) for s in selfs), default=0),
            "boom_down_ms": stat([s.get("boom_down_ms") for s in selfs]),
            "failsafe_ms": {name: stat(v) for name, v in fs.items()},
            "invariant_violations": int(sum(s.get("invariant_violations", 0) for s in selfs)),
            "watchdog_silence_ms_max": max(
                (t["watchdog_silence_ms_max"] for t in timing
                 if t.get("watchdog_silence_ms_max") is not None), default=None),
            "watchdog_ms": max((t["watchdog_ms"] for t in timing if "watchdog_ms" in t),
                               default=None),
            # how often the valve driver itself closed the valves, per run
            "watchdog_trips": stat([t.get("watchdog_trips") for t in timing]),
            "ctrl_gone_closes": stat([t.get("ctrl_gone_closes") for t in timing]),
        }
        g["perception"] = {
            "det_recall": stat([m["perception"].get("det_recall") for m in ms]),
            "det_precision": stat([m["perception"].get("det_precision") for m in ms]),
        }
        out.append(g)
    return out


def fmt(s: dict[str, Any] | None, digits: int = 2, pct: bool = False) -> str:
    if s is None:
        return "-"
    k = 100.0 if pct else 1.0
    unit = " %" if pct else ""
    if s["min"] == s["max"]:
        return f"{s['mean'] * k:.{digits}f}{unit}"
    return f"{s['mean'] * k:.{digits}f}{unit} ({s['min'] * k:.{digits}f}-{s['max'] * k:.{digits}f})"


def clock_lines(groups: list[dict[str, Any]]) -> str:
    """One sentence on the simulated autopilot's clock over all runs (empty without data)."""
    def span(key: str) -> tuple[float, float] | None:
        v = [x for g in groups for x in (g.get("clocks") or {}).get(key, []) if x is not None]
        return (min(v), max(v)) if v else None

    rate, wander = span("px4_rate_ppm"), span("px4_wander_ms")
    if rate is None or wander is None:
        return ""
    return ("Test bed: in these recordings the simulated autopilot's clock ran "
            f"{rate[0]:+.0f} to {rate[1]:+.0f} ppm against the host's raw clock and strayed at "
            f"most {wander[1]:.2f} ms from a straight line (limits 200 ppm and 2 ms).")


def frame_lines(groups: list[dict[str, Any]]) -> str:
    """One sentence on the ground-truth frame over all runs (empty without data)."""
    off = [x for g in groups for x in (g.get("frames") or {}).get("offset_cm", [])]
    lim = [x for g in groups for x in (g.get("frames") or {}).get("limit_cm", [])]
    none = [x for g in groups for x in (g.get("frames") or {}).get("no_verdict", [])]
    if not off or not lim:
        return ""
    text = ("Test bed: the ground-truth frame that the detections imply (the camera's) lay "
            f"within {max(off):.2f} cm of the recorder's, north and east, in {len(off)} "
            f"recording(s) (limit {max(lim):g} cm).")
    if none:
        text += (f" {len(none)} recording(s) had too few detections for this check: "
                 f"{', '.join(none)}.")
    return text


def spec_targets(groups: list[dict[str, Any]]) -> list[tuple[str, str, bool]]:
    """The targets of docs/SPEC.md section 10.3 against what was measured: (target,
    measured, met). A target is judged on the mean over the runs of each row it names;
    targets whose experiment has no runs are left out."""
    def find(exp: str, variant: str | None = None) -> list[dict[str, Any]]:
        return [g for g in groups
                if g["exp"] == exp and variant in (None, g["variant"]) and "full" in g["modes"]]

    def per_profile(gs: list[dict[str, Any]], key: str, digits: int, pct: bool) -> str:
        return ", ".join(f"{g['profile']} {fmt(g['modes']['full'][key], digits, pct)}" for g in gs)

    def means(gs: list[dict[str, Any]], key: str) -> list[float]:
        return [g["modes"]["full"][key]["mean"] if g["modes"]["full"][key] else float("nan")
                for g in gs]

    rows: list[tuple[str, str, bool]] = []
    e1 = find("E1")
    if e1:
        rows.append(("E1: `full` hits at least 95 % of the weeds at every speed",
                     per_profile(e1, "hit_rate", 1, True),
                     all(v >= 0.95 for v in means(e1, "hit_rate"))))
        def edge(g: dict[str, Any]) -> str:
            b = g["modes"]["full"]
            text = f"{g['profile']} {fmt(b['edge_p95_cm'])} cm"
            if b.get("edge_est_p95_cm"):
                text += f" (on the estimate: {b['edge_est_p95_cm']['mean']:.2f} cm)"
            return text

        rows.append(("E1: `full` edge error p95 at most 5 cm at every speed",
                     "; ".join(edge(g) for g in e1),
                     all(v <= 5.0 for v in means(e1, "edge_p95_cm"))))
    e23 = find("E2") + find("E3")
    if e23:
        rows.append(("E2, E3: `full` hits at least 90 % of the weeds while the speed changes",
                     per_profile(e23, "hit_rate", 1, True),
                     all(v >= 0.90 for v in means(e23, "hit_rate"))))
    for g in find("E4", "design"):
        ref = [r for r in e1 if r["profile"] == g["profile"]]
        if not ref:
            continue
        a, b = g["modes"]["full"], ref[0]["modes"]["full"]
        if not (a["hit_rate"] and b["hit_rate"] and a["center_p95_cm"] and b["center_p95_cm"]):
            continue
        rows.append((f"E4: `full` under CPU load is no worse than the E1 flights ({g['profile']}): "
                     "mean hit rate not below their lowest, mean strip centre p95 not above "
                     "their highest",
                     f"hit rate {fmt(a['hit_rate'], 1, True)} against "
                     f"{fmt(b['hit_rate'], 1, True)}; strip centre p95 "
                     f"{fmt(a['center_p95_cm'])} cm against {fmt(b['center_p95_cm'])} cm",
                     a["hit_rate"]["mean"] >= b["hit_rate"]["min"]
                     and a["center_p95_cm"]["mean"] <= b["center_p95_cm"]["max"]))
    for g in find("E8", "hang"):
        s = g["self"]
        silence = s.get("watchdog_silence_ms_max")
        limit = (s.get("watchdog_ms") or 0.0) + WATCHDOG_CHECK_MS
        rows.append(("E8 hang: the valve driver closes the valves within watchdog_ms + "
                     f"{WATCHDOG_CHECK_MS:.0f} ms ({limit:.0f} ms) of the frozen scheduler's "
                     "last message",
                     "the driver's watchdog did not trip" if silence is None
                     else f"longest silence before the valves closed: {silence:.1f} ms",
                     silence is not None and silence <= limit))
    for g in find("E8", "kill"):
        stuck = g["modes"]["full"]["stuck_open_ms"]
        closes = g["self"].get("ctrl_gone_closes")
        rows.append(("E8 kill: no spray outside the plan when the scheduler dies",
                     f"valves open past their windows for {fmt(stuck, 0)} ms; the driver closed "
                     f"them {fmt(closes, 1)} time(s) per run",
                     stuck is not None and stuck["max"] == 0))
    if groups:
        violations = sum(g["self"]["invariant_violations"] for g in groups)
        rows.append(("All runs: no valve open while telemetry is stale (safety invariant)",
                     f"{violations} violations in {sum(g['runs'] for g in groups)} runs",
                     violations == 0))
    return rows


def budget(groups: list[dict[str, Any]]) -> list[str]:
    """Markdown lines: what the edge error of mode full is made of, from the E1 runs."""
    e1 = [g for g in groups if g["exp"] == "E1" and "full" in g["modes"]
          and g["modes"]["full"].get("edge_est_p95_cm")]
    if not e1:
        return []
    jitter = sorted({j for g in e1 for j in g.get("valve_jitter_ms", [])})
    lines = ["", "## What the edge error of mode full is made of (E1)", "",
             "| profile | commands against the plan, p95 (cm) | landing against the plan, on the "
             "estimate, p95 (cm) | landing against the plan, on the true trajectory, p95 (cm) |"
             " strip centre against the weeds, p95 (cm) |",
             "|---|---|---|---|---|"]
    for g in e1:
        b = g["modes"]["full"]
        lines.append(f"| {g['profile']} | {fmt(g.get('cmd_vs_plan_p95_cm'))} | "
                     f"{fmt(b['edge_est_p95_cm'])} | {fmt(b['edge_p95_cm'])} | "
                     f"{fmt(b['center_p95_cm'])} |")
    lines += [
        "",
        "- *commands against the plan*: where the planner's own model puts the spray of each "
        "command, against the planned coordinate, with the recorded position estimate. This "
        "is the scheduler's timing alone: clock alignment, extrapolation of the telemetry, "
        "the 1 ms tick.",
        "- *landing against the plan, on the estimate*: adds the valve as the evaluator models "
        "it, its lag and a random jitter of "
        f"{', '.join(f'{j:g}' for j in jitter) or '?'} ms (standard deviation, an assumption). "
        "Jitter alone gives a p95 of 1.96 x jitter x speed.",
        "- *landing against the plan, on the true trajectory*: the edge error of "
        "docs/SPEC.md section 10.2. It adds the error of the autopilot's position estimate "
        "against the simulator's ground truth. The plan lives in the frame of that estimate "
        "when a weed is seen and when it is sprayed, so an offset common to both moments "
        "moves this number but not the spray relative to the weed.",
        "- *strip centre against the weeds*: ground truth only, the detector's error included. "
        "A nozzle also opens for a weed that ends within the margin beside its band. When "
        "such a strip joins the strip of a weed under the nozzle, the strip is longer than "
        "that weed and its centre lies off the weed's; these strips are counted here.",
        "- Each cell takes the larger of the on-edge and the off-edge p95 of a run."]
    return lines


def markdown(groups: list[dict[str, Any]], e9: dict[str, Any] | None,
             discarded: list[dict[str, Any]] | None = None) -> str:
    targets = sorted({t for g in groups for t in g["targets"]})
    lines = ["# SpotOn experiment summary", ""]
    if targets != ["qnx"]:
        lines += ["> **Development data.** Some runs below used the host reference scheduler "
                  f"(targets: {', '.join(targets)}), not the QNX guest. Do not publish.", ""]
    else:
        lines += ["All runs: spray scheduler, valve driver and bridge on the QNX 8.0 guest; "
                  "PX4 SIH vehicle and simulated field on the host. Simulation results.", ""]
    unsteady = [name for g in groups for name in g.get("clock_check_failed", [])]
    if unsteady:
        lines += [f"> **Test bed clocks not good in {len(unsteady)} run(s).** The check of the "
                  "scheduler's clock before the flight, or of the autopilot's simulated clock "
                  "in the recording, failed or was skipped, so their timing is not "
                  f"trustworthy: {', '.join(unsteady)}.", ""]
    elif targets == ["qnx"]:
        lines += ["Test bed: every flight passed the check of the guest's clock before take-off "
                  "and the check of the simulated autopilot's clock in its recording.", ""]
    clocks = clock_lines(groups)
    if clocks:
        lines += [clocks, ""]
    shifted = [name for g in groups for name in g.get("frame_check_failed", [])]
    if shifted:
        lines += [f"> **Ground-truth frame not good in {len(shifted)} run(s).** The camera and "
                  "the evaluation did not place the true pose in one frame, so where the spray "
                  f"landed against the weeds is not trustworthy: {', '.join(shifted)}.", ""]
    frames = frame_lines(groups)
    if frames:
        lines += [frames, ""]
    if discarded:
        names = ", ".join(d["run"] for d in discarded)
        lines += [f"{len(discarded)} recording(s) failed a check of the test bed (its clocks or "
                  "its ground-truth frame), were set aside whatever they showed, and the run "
                  f"was flown again (scripts/run_experiments.py): {names}.", ""]
    lines += ["Values are the mean over the runs of a row, with (min-max) when they differ.", "",
              "## Trigger modes (E1-E3)", "",
              "| exp | profile | runs | mode | hit rate | strip centre p95 (cm) |"
              " edge p95 (cm) | litres | saved vs blanket | crop hits |",
              "|---|---|---|---|---|---|---|---|---|---|"]
    for g in groups:
        if g["exp"] not in ("E1", "E2", "E3"):
            continue
        for mode in MODES:
            b = g["modes"].get(mode)
            if b is None:
                continue
            lines.append(
                f"| {g['exp']} | {g['profile']} | {g['runs']} | {MODE_LABEL[mode]} | "
                f"{fmt(b['hit_rate'], 1, True)} | {fmt(b['center_p95_cm'])} | "
                f"{fmt(b['edge_p95_cm'])} | {fmt(b['liters'], 3)} | "
                f"{fmt(b['savings_vs_blanket'], 1, True)} | {fmt(b['crop_hits'], 0)} |")
    lines += budget(groups)
    lines += ["", "## Faults and design ablations (E4-E10), mode full", "",
              "| exp | variant | runs | hit rate | missed weeds | stuck open (ms) | unplanned (m) |"
              " failsafe (ms) | driver down (ms) | closed by the driver | detections dropped |"
              " executor overruns | invariant violations |",
              "|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for g in groups:
        if g["exp"] in ("E1", "E2", "E3"):
            continue
        b = g["modes"].get("full")
        if b is None:
            continue
        s = g["self"]
        fs = ", ".join(f"{name} {fmt(v, 0)}" for name, v in s["failsafe_ms"].items()
                       if v and v["max"] > 0) or "0"
        by_driver = ", ".join(
            f"{label} {fmt(s.get(key), 1)}"
            for key, label in (("watchdog_trips", "watchdog"),
                               ("ctrl_gone_closes", "scheduler gone"))
            if s.get(key) and s[key]["max"] > 0) or "0"
        lines.append(
            f"| {g['exp']} | {g['variant']} | {g['runs']} | {fmt(b['hit_rate'], 1, True)} | "
            f"{fmt(b['missed_weeds'], 1)} | {fmt(b['stuck_open_ms'], 0)} | "
            f"{fmt(b['unplanned_spray_m'])} | {fs} | {fmt(s['boom_down_ms'], 0)} | {by_driver} | "
            f"{s['det_dropped_max']} | {s['overruns_max']} | {s['invariant_violations']} |")
    wd = [g["self"]["watchdog_silence_ms_max"] for g in groups
          if g["self"]["watchdog_silence_ms_max"] is not None]
    lines += ["", "*closed by the driver*: times per run that the valve driver closed the valves "
                  "on its own, because the scheduler was silent (watchdog) or because its "
                  "connection went away (scheduler gone).",
              "", "*executor overruns*: SpotOn's self-diagnostic counter: the largest number, in "
                  "one run, of 1 ms ticks that its executor started a tick or more late. The "
                  "guest is a virtual machine whose virtual CPUs the host can pause, so on this "
                  "test bed the counter also contains those pauses. It is not a measurement of "
                  "the operating system."]
    if wd:
        lines += ["", f"Longest scheduler silence before the driver's watchdog closed the valves: "
                      f"{max(wd):.1f} ms (design limit: watchdog_ms + 10 ms check period)."]
    if e9:
        lines += ["", "## Calibration error (E9), mode full, one recorded flight re-evaluated", "",
                  "| true plant | hit rate | strip centre p95 (cm) | edge p95 (cm) |"
                  " on-edge mean (cm) |",
                  "|---|---|---|---|---|"]
        for label, r in e9.items():
            edge = edge_p95(r)
            lines.append(f"| {label} | {r['hit_rate'] * 100:.1f} % | "
                         f"{r['center_err_cm']['p95_abs']} | {'-' if edge is None else edge} | "
                         f"{r['edge_err_on_cm']['mean']} |")
    met = spec_targets(groups)
    if met:
        lines += ["", "## Targets (docs/SPEC.md section 10.3)", "",
                  "Judged on the mean over the runs of each row.", "",
                  "| target | measured | met |", "|---|---|---|"]
        lines += [f"| {t} | {measured} | {'yes' if ok else '**no**'} |" for t, measured, ok in met]
    lines += ["", "Valve lag, valve jitter and spray drift are modelling assumptions "
                  "(config/spoton.yaml, section plant).", ""]
    return "\n".join(lines)


def charts(groups: list[dict[str, Any]], out: Path) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    core = [g for g in groups if g["exp"] in ("E1", "E2", "E3")]
    if core:
        for fname, key, ylabel, scale in (
                ("hit_rate.png", "hit_rate", "weeds hit (%)", 100.0),
                ("center_err.png", "center_p95_cm", "strip centre error, p95 (cm)", 1.0)):
            fig, ax = plt.subplots(figsize=(9, 4.2), dpi=130)
            x = np.arange(len(core))
            width = 0.26
            for i, mode in enumerate(MODES):
                vals = [(g["modes"].get(mode) or {}).get(key) for g in core]
                mean = np.array([v["mean"] * scale if v else np.nan for v in vals])
                lo = np.array([(v["mean"] - v["min"]) * scale if v else 0 for v in vals])
                hi = np.array([(v["max"] - v["mean"]) * scale if v else 0 for v in vals])
                ax.bar(x + (i - 1) * width, mean, width, yerr=[lo, hi], capsize=2,
                       label=MODE_LABEL[mode], color=COLORS[mode])
            ax.set_xticks(x)
            ax.set_xticklabels([g["profile"] for g in core])
            ax.set_ylabel(ylabel)
            ax.set_xlabel("speed profile (m/s)")
            if key == "hit_rate":
                ax.set_ylim(0, 105)
            ax.grid(axis="y", alpha=0.3)
            ax.set_axisbelow(True)
            ax.legend(frameon=False, ncols=3, loc="upper center", bbox_to_anchor=(0.5, 1.13))
            for side in ("top", "right"):
                ax.spines[side].set_visible(False)
            fig.tight_layout()
            fig.savefig(out / fname)
            plt.close(fig)

    faults = [g for g in groups if g["exp"] not in ("E1", "E2", "E3") and "full" in g["modes"]]
    if faults:
        fig, ax = plt.subplots(figsize=(9, 4.2), dpi=130)
        labels = [f"{g['exp']}\n{g['variant']}" for g in faults]
        vals = [g["modes"]["full"]["hit_rate"] for g in faults]
        mean = np.array([v["mean"] * 100 for v in vals])
        lo = np.array([(v["mean"] - v["min"]) * 100 for v in vals])
        hi = np.array([(v["max"] - v["mean"]) * 100 for v in vals])
        ax.bar(np.arange(len(faults)), mean, 0.6, yerr=[lo, hi], capsize=2, color=COLORS["full"])
        ax.set_xticks(np.arange(len(faults)))
        ax.set_xticklabels(labels, fontsize=8)
        ax.set_ylabel("weeds hit, mode full (%)")
        ax.set_ylim(0, 105)
        ax.grid(axis="y", alpha=0.3)
        ax.set_axisbelow(True)
        for side in ("top", "right"):
            ax.spines[side].set_visible(False)
        fig.tight_layout()
        fig.savefig(out / "faults.png")
        plt.close(fig)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--runs-dir", default=str(REPO_ROOT / "experiments" / "runs"))
    ap.add_argument("--out", default=str(REPO_ROOT / "experiments" / "summary"))
    args = ap.parse_args()

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    runs = load_runs(Path(args.runs_dir))
    if not runs:
        print(f"no experiment runs in {args.runs_dir}")
        return
    groups = summarise(runs)
    e9_path = out / "e9_calibration.json"
    e9 = json.loads(e9_path.read_text(encoding="utf-8")) if e9_path.exists() else None
    gone_path = out / "discarded.json"      # written by scripts/run_experiments.py
    gone = json.loads(gone_path.read_text(encoding="utf-8")) if gone_path.exists() else None
    (out / "summary.json").write_text(json.dumps(groups, indent=2), encoding="utf-8")
    (out / "summary.md").write_text(markdown(groups, e9, gone), encoding="utf-8")
    try:
        charts(groups, out)
    except ImportError:
        print("matplotlib not installed: no charts")
    print(f"{len(runs)} runs in {len(groups)} groups -> {out / 'summary.md'}")


if __name__ == "__main__":
    main()
