"""Summarise experiment runs: tables (Markdown, JSON) and charts (PNG).

Reads metrics.json of every run in experiments/runs/ that carries an experiment tag
(written by scripts/run_experiments.py) and writes experiments/summary/:

  summary.json       all groups and numbers
  summary.md         tables ready to paste into the README, the edge error of mode full
                     taken apart, and the targets of the specification against the results
  hit_rate.png       hit rate by speed profile and trigger mode (E1-E3)
  center_err.png     strip centre error p95 by profile and mode (E1-E3)
  faults.png         full-mode hit rate in the fault experiments (E4-E10)

The sorter scene's runs (experiments/runs_sorter/, S1-S4, docs/SORTER.md) give the same
files in the sorter's terms: defects ejected, good items hit, how long the jets were
open, and the targets of docs/SORTER.md.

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
PROFILE_ORDER = {"drone": ("const3", "const5", "const7", "step7to3", "step3to7", "ramp3to7"),
                 "sorter": ("const1", "const2", "const3", "step3to1", "step1to3", "ramp1to3",
                            "stop2")}
DRONE_CORE = ("E1", "E2", "E3")
SORTER_CORE = ("S1", "S2", "S3")
SORTER_EDGE_P95_CM = 1.0    # docs/SORTER.md: a fifth of the smallest defect's diameter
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
        names = PROFILE_ORDER[str(groups[key][0].get("scene", "drone"))]
        prof = names.index(key[2]) if key[2] in names else 99
        return (int(key[0][1:]), key[1], prof)

    out = []
    for key in sorted(groups, key=order):
        ms = groups[key]
        g: dict[str, Any] = {"exp": key[0], "variant": key[1], "profile": key[2], "runs": len(ms),
                             "scene": str(ms[0].get("scene", "drone")),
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
                "crop_hit_rate": stat([b["crop_hits"] / b["crops"] if b.get("crops") else None
                                       for b in banks]),
                "open_s": stat([b.get("open_s") for b in banks]),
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
            # runs in which the host's detector did not report every target: (run, missed, all)
            "undetected": [(m["_name"], len(m["perception"]["undetected_weed_ids"]),
                            next(iter(m["banks"].values()))["weeds"])
                           for m in ms if m["perception"].get("undetected_weed_ids")],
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


def clock_lines(groups: list[dict[str, Any]], source: str = "the simulated autopilot") -> str:
    """One sentence on the simulated autopilot's (or belt's) clock over all runs (empty
    without data)."""
    def span(key: str) -> tuple[float, float] | None:
        v = [x for g in groups for x in (g.get("clocks") or {}).get(key, []) if x is not None]
        return (min(v), max(v)) if v else None

    rate, wander = span("px4_rate_ppm"), span("px4_wander_ms")
    if rate is None or wander is None:
        return ""
    return (f"Test bed: in these recordings {source}'s clock ran "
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


def _find(groups: list[dict[str, Any]], exp: str,
          variant: str | None = None) -> list[dict[str, Any]]:
    return [g for g in groups
            if g["exp"] == exp and variant in (None, g["variant"]) and "full" in g["modes"]]


def _per_profile(gs: list[dict[str, Any]], key: str, digits: int, pct: bool) -> str:
    return ", ".join(f"{g['profile']} {fmt(g['modes']['full'][key], digits, pct)}" for g in gs)


def _means(gs: list[dict[str, Any]], key: str) -> list[float]:
    return [g["modes"]["full"][key]["mean"] if g["modes"]["full"][key] else float("nan")
            for g in gs]


def _fault_targets(groups: list[dict[str, Any]], exp: str,
                   valves: str, spray: str) -> list[tuple[str, str, bool]]:
    """Scheduler frozen ("hang") and killed ("kill"): the valve driver's own guarantees."""
    rows: list[tuple[str, str, bool]] = []
    for g in _find(groups, exp, "hang"):
        s = g["self"]
        silence = s.get("watchdog_silence_ms_max")
        limit = (s.get("watchdog_ms") or 0.0) + WATCHDOG_CHECK_MS
        rows.append((f"{exp} hang: the valve driver closes the {valves} within watchdog_ms + "
                     f"{WATCHDOG_CHECK_MS:.0f} ms ({limit:.0f} ms) of the frozen scheduler's "
                     "last message",
                     "the driver's watchdog did not trip" if silence is None
                     else f"longest silence before the {valves} closed: {silence:.1f} ms",
                     silence is not None and silence <= limit))
    for g in _find(groups, exp, "kill"):
        stuck = g["modes"]["full"]["stuck_open_ms"]
        closes = g["self"].get("ctrl_gone_closes")
        rows.append((f"{exp} kill: no {spray} outside the plan when the scheduler dies",
                     f"{valves} open past their windows for {fmt(stuck, 0)} ms; the driver "
                     f"closed them {fmt(closes, 1)} time(s) per run",
                     stuck is not None and stuck["max"] == 0))
    return rows


def _invariant_target(groups: list[dict[str, Any]], valve: str) -> list[tuple[str, str, bool]]:
    if not groups:
        return []
    violations = sum(g["self"]["invariant_violations"] for g in groups)
    return [(f"All runs: no {valve} open while telemetry is stale (safety invariant)",
             f"{violations} violations in {sum(g['runs'] for g in groups)} runs",
             violations == 0)]


def spec_targets(groups: list[dict[str, Any]]) -> list[tuple[str, str, bool]]:
    """The targets of docs/SPEC.md section 10.3 against what was measured: (target,
    measured, met). A target is judged on the mean over the runs of each row it names;
    targets whose experiment has no runs are left out."""
    def find(exp: str, variant: str | None = None) -> list[dict[str, Any]]:
        return _find(groups, exp, variant)

    per_profile, means = _per_profile, _means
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
    rows += _fault_targets(groups, "E8", "valves", "spray")
    rows += _invariant_target(groups, "valve")
    return rows


def sorter_targets(groups: list[dict[str, Any]]) -> list[tuple[str, str, bool]]:
    """The targets of docs/SORTER.md, set before the sorter's runs, against the results."""
    rows: list[tuple[str, str, bool]] = []
    s1 = _find(groups, "S1")
    if s1:
        rows.append(("S1: `full` ejects at least 95 % of the defects at every belt speed",
                     _per_profile(s1, "hit_rate", 1, True),
                     all(v >= 0.95 for v in _means(s1, "hit_rate"))))
        rows.append((f"S1: `full` jet edge error p95 at most {SORTER_EDGE_P95_CM:g} cm at every "
                     "belt speed",
                     "; ".join(f"{g['profile']} {fmt(g['modes']['full']['edge_p95_cm'])} cm"
                               for g in s1),
                     all(v <= SORTER_EDGE_P95_CM for v in _means(s1, "edge_p95_cm"))))
    s2 = _find(groups, "S2")
    if s2:
        rows.append(("S2: `full` ejects at least 90 % of the defects while the belt speed "
                     "changes", _per_profile(s2, "hit_rate", 1, True),
                     all(v >= 0.90 for v in _means(s2, "hit_rate"))))
    s3 = _find(groups, "S3")
    if s3:
        rows.append(("S3: `full` ejects at least 90 % of the defects when the belt stops and "
                     "restarts", _per_profile(s3, "hit_rate", 1, True),
                     all(v >= 0.90 for v in _means(s3, "hit_rate"))))
    rows += _fault_targets(groups, "S4", "jets", "jet")
    rows += _invariant_target(groups, "jet")
    return rows


def budget(groups: list[dict[str, Any]], exp: str = "E1") -> list[str]:
    """Markdown lines: what the edge error of mode full is made of, from the E1 runs (S1
    in the sorter scene)."""
    e1 = [g for g in groups if g["exp"] == exp and "full" in g["modes"]
          and g["modes"]["full"].get("edge_est_p95_cm")]
    if not e1:
        return []
    sorter = exp == "S1"
    targets = "defects" if sorter else "weeds"
    jitter = sorted({j for g in e1 for j in g.get("valve_jitter_ms", [])})
    lines = ["", f"## What the edge error of mode full is made of ({exp})", "",
             "| profile | commands against the plan, p95 (cm) | landing against the plan, on the "
             "estimate, p95 (cm) | landing against the plan, on the true trajectory, p95 (cm) |"
             f" strip centre against the {targets}, p95 (cm) |",
             "|---|---|---|---|---|"]
    for g in e1:
        b = g["modes"]["full"]
        lines.append(f"| {g['profile']} | {fmt(g.get('cmd_vs_plan_p95_cm'))} | "
                     f"{fmt(b['edge_est_p95_cm'])} | {fmt(b['edge_p95_cm'])} | "
                     f"{fmt(b['center_p95_cm'])} |")
    if sorter:
        return lines + [
            "",
            "- *commands against the plan*: where the planner's own model puts the air pulse "
            "of each command, against the planned coordinate, with the recorded belt encoder "
            "reading. This is the scheduler's timing alone: clock alignment, extrapolation of "
            "the encoder reading, the 1 ms tick.",
            "- *landing against the plan, on the estimate*: adds the valve as the evaluator "
            "models it, its lag and a random jitter of "
            f"{', '.join(f'{j:g}' for j in jitter) or '?'} ms (standard deviation, an "
            "assumption). Jitter alone gives a p95 of 1.96 x jitter x speed.",
            "- *landing against the plan, on the true trajectory*: adds the encoder's error "
            "against the belt's exact travel (counts of 0.1 mm, speed over 10 ms).",
            "- *strip centre against the defects*: ground truth only, the detector's error "
            "included. A jet opens for every defect in its band, and defects in one band that "
            "lie closer together than the planner merges (2 cm) share one strip, whose centre "
            "lies between them. Such strips are counted here, so this value does not measure "
            "timing.",
            "- Each cell takes the larger of the on-edge and the off-edge p95 of a run."]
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


def test_bed_lines(groups: list[dict[str, Any]], discarded: list[dict[str, Any]] | None,
                   clock_source: str) -> list[str]:
    """The paragraphs on the test bed's checks that head both scenes' summaries."""
    targets = sorted({t for g in groups for t in g["targets"]})
    lines: list[str] = []
    unsteady = [name for g in groups for name in g.get("clock_check_failed", [])]
    if unsteady:
        lines += [f"> **Test bed clocks not good in {len(unsteady)} run(s).** The check of the "
                  f"scheduler's clock before the run, or of {clock_source}'s simulated clock "
                  "in the recording, failed or was skipped, so their timing is not "
                  f"trustworthy: {', '.join(unsteady)}.", ""]
    elif targets == ["qnx"]:
        lines += ["Test bed: every run passed the check of the guest's clock before it started "
                  f"and the check of {clock_source}'s simulated clock in its recording.", ""]
    clocks = clock_lines(groups, clock_source)
    if clocks:
        lines += [clocks, ""]
    shifted = [name for g in groups for name in g.get("frame_check_failed", [])]
    if shifted:
        lines += [f"> **Ground-truth frame not good in {len(shifted)} run(s).** The camera and "
                  "the evaluation did not place the true pose in one frame, so where the "
                  f"valves acted against the targets is not trustworthy: {', '.join(shifted)}.",
                  ""]
    frames = frame_lines(groups)
    if frames:
        lines += [frames, ""]
    if discarded:
        names = ", ".join(d["run"] for d in discarded)
        lines += [f"{len(discarded)} recording(s) failed a check of the test bed (its clocks or "
                  "its ground-truth frame), were set aside whatever they showed, and the run "
                  f"was done again (scripts/run_experiments.py): {names}.", ""]
    return lines


def detector_lines(groups: list[dict[str, Any]]) -> list[str]:
    """A note on the defects that the host's detector (not under test) did not report: they
    count as missed in every mode, whatever the scheduler did."""
    missed = [u for g in groups if g["exp"] in SORTER_CORE for u in g["perception"]["undetected"]]
    if not missed:
        return ["", "*defects ejected*: of all defects on the belt. The host's detector reported "
                    "every defect in every run."]
    runs = ", ".join(f"{name} ({n} of {total})" for name, n, total in missed)
    return ["", "*defects ejected*: of all defects on the belt, also those that the host's "
                "detector (part of the test bed, not of the system under test) did not report; "
                "no mode can eject those. It missed defects in "
                f"{len(missed)} run(s): {runs}."]


def markdown_sorter(groups: list[dict[str, Any]],
                    discarded: list[dict[str, Any]] | None = None) -> str:
    """The sorter scene's summary (docs/SORTER.md): S1-S3 by belt speed profile and trigger
    mode, S4 scheduler faults, and the targets set before the runs."""
    targets = sorted({t for g in groups for t in g["targets"]})
    lines = ["# SpotOn sorter experiment summary", ""]
    if targets != ["qnx"]:
        lines += ["> **Development data.** Some runs below used the host reference scheduler "
                  f"(targets: {', '.join(targets)}), not the QNX guest. Do not publish.", ""]
    else:
        lines += ["All runs: the scheduler, valve driver and bridge of the drone scene, the same "
                  "binaries, on the QNX 8.0 guest with the sorter's configuration "
                  "(config/sorter.yaml); belt simulator, camera and items on the host. "
                  "Simulation results.", ""]
    lines += test_bed_lines(groups, discarded, "the belt simulator")
    lines += ["Values are the mean over the runs of a row, with (min-max) when they differ.", "",
              "## Belt speed (S1-S3)", "",
              "| exp | profile | runs | mode | defects ejected | jet centre p95 (cm) |"
              " edge p95 (cm) | jets open (s) | good items hit |",
              "|---|---|---|---|---|---|---|---|---|"]
    for g in groups:
        if g["exp"] not in SORTER_CORE:
            continue
        for mode in MODES:
            b = g["modes"].get(mode)
            if b is None:
                continue
            lines.append(
                f"| {g['exp']} | {g['profile']} | {g['runs']} | {MODE_LABEL[mode]} | "
                f"{fmt(b['hit_rate'], 1, True)} | {fmt(b['center_p95_cm'])} | "
                f"{fmt(b['edge_p95_cm'])} | {fmt(b['open_s'])} | "
                f"{fmt(b['crop_hit_rate'], 1, True)} |")
    lines += detector_lines(groups)
    lines += ["", "*jet centre p95*: the centre of each open jet's strip against the defects "
                  "under it. Defects in one band that lie closer together than 2 cm share one "
                  "strip, whose centre lies between them, so this value does not measure timing; "
                  "the edge error does.",
              "", "*good items hit*: good items with at least "
                  "10 % of their area under an open jet, of all good items on the belt (the "
                  "sorter would lose them). A jet is 10 cm wide and opens over the whole width "
                  "of every band a defect touches, so good items beside a defect are hit even "
                  "when the timing is exact.",
              "", "*jets open*: the time the jets of one bank were open in one run, summed over "
                  "the jets (air use is not modelled)."]
    lines += budget(groups, "S1")
    lines += ["", "## Scheduler faults (S4), mode full", "",
              "| exp | variant | runs | defects ejected | missed defects | jet open past its "
              "window (ms) | failsafe (ms) | closed by the driver | executor overruns |"
              " invariant violations |",
              "|---|---|---|---|---|---|---|---|---|---|"]
    for g in groups:
        if g["exp"] in SORTER_CORE:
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
            f"{fmt(b['missed_weeds'], 1)} | {fmt(b['stuck_open_ms'], 0)} | {fs} | {by_driver} | "
            f"{s['overruns_max']} | {s['invariant_violations']} |")
    wd = [g["self"]["watchdog_silence_ms_max"] for g in groups
          if g["self"]["watchdog_silence_ms_max"] is not None]
    lines += ["", "*closed by the driver*: times per run that the valve driver closed the jets "
                  "on its own, because the scheduler was silent (watchdog) or because its "
                  "connection went away (scheduler gone). A closed jet ejects nothing: the "
                  "defects it would have removed stay on the belt.",
              "", "*executor overruns*: the largest number, in one run, of 1 ms ticks that the "
                  "executor started a tick or more late; on this test bed that includes pauses "
                  "of the virtual machine. It is not a measurement of the operating system."]
    if wd:
        lines += ["", f"Longest scheduler silence before the driver's watchdog closed the jets: "
                      f"{max(wd):.1f} ms (design limit: watchdog_ms + 10 ms check period)."]
    met = sorter_targets(groups)
    if met:
        lines += ["", "## Targets (docs/SORTER.md, set before the runs)", "",
                  "Judged on the mean over the runs of each row.", "",
                  "| target | measured | met |", "|---|---|---|"]
        lines += [f"| {t} | {measured} | {'yes' if ok else '**no**'} |" for t, measured, ok in met]
    lines += ["", "Valve lag and jitter, the air pulse's flight, the belt drive and the encoder "
                  "are modelling assumptions (config/sorter.yaml, sections planner, plant, "
                  "belt).", ""]
    return "\n".join(lines)


def markdown(groups: list[dict[str, Any]], e9: dict[str, Any] | None,
             discarded: list[dict[str, Any]] | None = None) -> str:
    if groups and all(g.get("scene") == "sorter" for g in groups):
        return markdown_sorter(groups, discarded)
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

    sorter = bool(groups) and all(g.get("scene") == "sorter" for g in groups)
    core_ids = SORTER_CORE if sorter else DRONE_CORE
    core = [g for g in groups if g["exp"] in core_ids]
    if core:
        hit_label = "defects ejected (%)" if sorter else "weeds hit (%)"
        centre_label = ("jet centre error, p95 (cm)" if sorter
                        else "strip centre error, p95 (cm)")
        for fname, key, ylabel, scale in (
                ("hit_rate.png", "hit_rate", hit_label, 100.0),
                ("center_err.png", "center_p95_cm", centre_label, 1.0)):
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
            ax.set_xlabel("belt speed profile (m/s)" if sorter else "speed profile (m/s)")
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

    faults = [g for g in groups if g["exp"] not in core_ids and "full" in g["modes"]]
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
        ax.set_ylabel("defects ejected, mode full (%)" if sorter else "weeds hit, mode full (%)")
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
