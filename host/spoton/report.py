"""Summarise experiment runs: tables (Markdown, JSON) and charts (PNG).

Reads metrics.json of every run in experiments/runs/ that carries an experiment tag
(written by scripts/run_experiments.py) and writes experiments/summary/:

  summary.json       all groups and numbers
  summary.md         tables ready to paste into the README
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
MODE_LABEL = {"full": "full (SpotOn)", "distance": "distance only", "time": "fixed time"}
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
                "edge_on_p95_cm": stat([b["edge_err_on_cm"]["p95_abs"] for b in banks]),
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
        g["clocks"] = {
            "guest_preflight_ppm": [
                ((t.get("clock_check") or {}).get("guest") or {}).get("rate_ppm") for t in timing],
            "px4_rate_ppm": [((t.get("clocks") or {}).get("px4") or {}).get("rate_ppm")
                             for t in timing],
            "px4_wander_ms": [((t.get("clocks") or {}).get("px4") or {}).get("wander_ms")
                              for t in timing],
        }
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
    """One sentence on the test bed's clocks over all runs (empty without the data)."""
    def span(key: str) -> tuple[float, float] | None:
        v = [x for g in groups for x in (g.get("clocks") or {}).get(key, []) if x is not None]
        return (min(v), max(v)) if v else None

    guest, rate, wander = span("guest_preflight_ppm"), span("px4_rate_ppm"), span("px4_wander_ms")
    if guest is None or rate is None or wander is None:
        return ""
    return ("Test bed clocks, against the host's raw clock: the scheduler's clock ran "
            f"{guest[0]:+.0f} to {guest[1]:+.0f} ppm (measured before each flight), the "
            f"autopilot's simulated clock {rate[0]:+.0f} to {rate[1]:+.0f} ppm and strayed "
            f"at most {wander[1]:.2f} ms from a straight line (measured in each recording).")


def markdown(groups: list[dict[str, Any]], e9: dict[str, Any] | None) -> str:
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
    clocks = clock_lines(groups)
    if clocks:
        lines += [clocks, ""]
    lines += ["Values are the mean over the runs of a row, with (min-max) when they differ.", "",
              "## Trigger modes (E1-E3)", "",
              "| exp | profile | runs | mode | hit rate | strip centre p95 (cm) |"
              " on-edge p95 (cm) | litres | saved vs blanket | crop hits |",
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
                f"{fmt(b['edge_on_p95_cm'])} | {fmt(b['liters'], 3)} | "
                f"{fmt(b['savings_vs_blanket'], 1, True)} | {fmt(b['crop_hits'], 0)} |")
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
                  "connection went away (scheduler gone)."]
    if wd:
        lines += ["", f"Longest scheduler silence before the driver's watchdog closed the valves: "
                      f"{max(wd):.1f} ms (design limit: watchdog_ms + 10 ms check period)."]
    if e9:
        lines += ["", "## Calibration error (E9), mode full, one recorded flight re-evaluated", "",
                  "| true plant | hit rate | strip centre p95 (cm) | on-edge mean (cm) |",
                  "|---|---|---|---|"]
        for label, r in e9.items():
            lines.append(f"| {label} | {r['hit_rate'] * 100:.1f} % | "
                         f"{r['center_err_cm']['p95_abs']} | {r['edge_err_on_cm']['mean']} |")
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
    (out / "summary.json").write_text(json.dumps(groups, indent=2), encoding="utf-8")
    (out / "summary.md").write_text(markdown(groups, e9), encoding="utf-8")
    try:
        charts(groups, out)
    except ImportError:
        print("matplotlib not installed: no charts")
    print(f"{len(runs)} runs in {len(groups)} groups -> {out / 'summary.md'}")


if __name__ == "__main__":
    main()
