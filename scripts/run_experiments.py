#!/usr/bin/env python3
"""Run the SpotOn experiments of docs/SPEC.md section 10 and summarise them.

  run_experiments.py --suite core      E1-E3: speed profiles x seeds, three trigger modes
  run_experiments.py --suite faults    E4-E10: load, flood, process kills, detector and
                                       telemetry loss, calibration error
  run_experiments.py --suite all
  run_experiments.py --only E6 --reps 2     one experiment, fewer repetitions
  run_experiments.py --list

  run_experiments.py --scene sorter --suite all    S1-S4, the conveyor sorter scene
                                       (docs/SORTER.md): runs in experiments/runs_sorter/,
                                       summary in experiments/summary_sorter/. On the
                                       guest it switches to the sorter's configuration
                                       first (scripts/qnx_scene.sh) and back to the drone's
                                       at the end.

Every run is one flight (scripts/run_demo.sh) with its own directory in
experiments/runs/; a run that already has metrics.json is skipped, so an interrupted
suite can be resumed. The summary goes to experiments/summary/ (spoton.report).

A flight on the guest whose recording fails a check of the test bed says nothing about
SpotOn: the clocks (evaluator.py, timing.clocks: the simulated autopilot stalled or its
clock ran off) or the ground-truth frame (truth_frame: the camera and the evaluation did
not place the true pose in one frame). It is moved to experiments/runs_discarded/,
listed in experiments/summary/discarded.json, and flown again, at most twice. The rule
looks only at these checks, never at what the flight achieved.

Before each flight the script waits until the host's CPUs are less than --max-busy
(50 % by default) busy over a few seconds: other work on the host delays the guest's
virtual CPUs and the host-side simulators. It does not use the load average, which the
guests' virtual CPUs, waking 1000 times a second, keep near 7 on an idle host.

All comparisons are between SpotOn's own configurations: its three trigger modes, and
for E4/E5 a design ablation (our priority and scheduling choices switched off). Nothing
here measures the operating system.

--target refsched runs the host reference scheduler instead of the QNX guest. That is
for developing this script; published numbers come from --target qnx only.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "host"))

from spoton.config import load_config  # noqa: E402

FAULT = "scripts/fault.sh"
TESTBED_RETRIES = 2     # flights flown again when a check of the test bed did not pass
SCHED = load_config(None)["sched"]


@dataclass
class Exp:
    id: str
    title: str
    profiles: tuple[str, ...] = ("const5",)
    reps: int = 3                       # seeds 1..reps, or repetitions of seed 1
    vary_seed: bool = True
    hooks: tuple[str, ...] = ()
    fallback: str | None = None
    needs_guest: bool = False           # uses a fault that only exists on the QNX guest
    guest_env: dict[str, str] = field(default_factory=dict)   # restart the guest with these
    variant: str = ""                   # distinguishes design and ablation runs


# E4: spinning threads on every CPU of the guest while the vehicle sprays. cpuhog runs at
# most 60 s per call, so one is started at the beginning of every lane; it ends in the
# turn, before the next one is started (the guest's sshd sits below the load).
HOG = tuple(f"{lane}:0.02:{FAULT} cpuhog -p {SCHED['cpuhog_prio']} -d 25" for lane in range(3))

# E6, E8: armed a third of the way into lane 1, the kill happens when two nozzles are open
# together (the next cluster of weeds), so there is spray flowing in every repetition.
KILL = f"1:0.35:{FAULT} slay-open {{}} 2"

EXPERIMENTS: list[Exp] = [
    Exp("E1", "constant speed", ("const3", "const5", "const7")),
    Exp("E2", "speed step", ("step7to3", "step3to7")),
    Exp("E3", "speed ramp", ("ramp3to7",)),
    Exp("E4", "CPU load below the executor (design)", hooks=HOG, needs_guest=True,
        variant="design"),
    Exp("E4", "CPU load above the executor (ablation)", hooks=HOG, needs_guest=True,
        guest_env={"SPOTON_SCHED_ARGS": f"-p {SCHED['ablation_exec_prio']}"},
        variant="ablation"),
    Exp("E5", "detection flood, det_rx sporadic (design)",
        hooks=(f"1:0.05:{FAULT} detflood 15",), variant="design"),
    Exp("E5", "detection flood, det_rx FIFO above telemetry (ablation)",
        hooks=(f"1:0.05:{FAULT} detflood 15",), needs_guest=True,
        guest_env={"SPOTON_BRIDGE_ARGS": "-D fifo:55"}, variant="ablation"),
    Exp("E6", "valve driver killed mid-pass", hooks=(KILL.format("boom"),), reps=5,
        vary_seed=False, needs_guest=True),
    Exp("E7", "detector killed, fallback stop", hooks=(f"1:0.4:{FAULT} perception-kill",),
        fallback="stop", vary_seed=False, variant="stop"),
    Exp("E7", "detector killed, fallback blanket", hooks=(f"1:0.4:{FAULT} perception-kill",),
        fallback="blanket", vary_seed=False, variant="blanket"),
    Exp("E8", "scheduler killed mid-pass", hooks=(KILL.format("spraysched"),), reps=5,
        vary_seed=False, needs_guest=True, variant="kill"),
    Exp("E8", "scheduler frozen for 300 ms mid-pass", hooks=(f"1:0.35:{FAULT} hang-open 0.3",),
        reps=5, vary_seed=False, needs_guest=True, variant="hang"),
    Exp("E10", "telemetry cut for 300 ms", hooks=(f"1:0.5:{FAULT} tel-drop 300",),
        vary_seed=False),
    # The cut above falls where no valve is open. This one waits for two open nozzles, so the
    # failsafe has spray to close (armed a third of the way into lane 1, as E6 and E8 are).
    Exp("E10", "telemetry cut for 300 ms while two nozzles are open",
        hooks=(f"1:0.35:{FAULT} tel-drop-open 300",), reps=3, vary_seed=False,
        needs_guest=True, variant="over-weed"),
]
CORE = ("E1", "E2", "E3")

# The sorter scene (docs/SORTER.md): one pass of the belt is one run. S4 arms its fault a
# third of the way along the belt and fires it when a jet is open.
SORTER_EXPERIMENTS: list[Exp] = [
    Exp("S1", "constant belt speed", ("const1", "const2", "const3")),
    Exp("S2", "belt speed step and ramp", ("step3to1", "step1to3", "ramp1to3")),
    Exp("S3", "belt stops for 2 s and restarts", ("stop2",)),
    Exp("S4", "scheduler killed while a jet is open", ("const2",),
        hooks=(f"0:0.35:{FAULT} slay-open spraysched 1",), reps=5, vary_seed=False,
        needs_guest=True, variant="kill"),
    Exp("S4", "scheduler frozen for 300 ms while a jet is open", ("const2",),
        hooks=(f"0:0.35:{FAULT} hang-open 0.3 1",), reps=5, vary_seed=False,
        needs_guest=True, variant="hang"),
]
SORTER_CORE = ("S1", "S2", "S3")

SCENES = {   # config file (None: config/spoton.yaml), experiments, core suite, data dirs
    "drone": (None, EXPERIMENTS, CORE, "runs", "summary"),
    "sorter": ("config/sorter.yaml", SORTER_EXPERIMENTS, SORTER_CORE, "runs_sorter",
               "summary_sorter"),
}

# E9 re-evaluates one recorded E1 flight against different "true" valve and drift values:
# (operation, value) per plant key, "x" scales the configured value, "+" adds to it and
# "=" replaces it.
E9_BASE = "E1-const5-s1"
E9_CASES = {
    "nominal": {},
    "drift_tau -30%": {"drift_tau_s": ("x", 0.7)},
    "drift_tau +30%": {"drift_tau_s": ("x", 1.3)},
    "lag -20 ms": {"lag_open_s": ("+", -0.020), "lag_close_s": ("+", -0.020)},
    "lag +20 ms": {"lag_open_s": ("+", 0.020), "lag_close_s": ("+", 0.020)},
    "no valve jitter": {"jitter_s": ("=", 0.0)},
}


def guest_scene(scene: str, config: str | None) -> None:
    """Make the guest run this scene's configuration, if it does not already."""
    from spoton.runner import check_guest_conf

    try:
        check_guest_conf(load_config(ROOT / (config or "config/spoton.yaml")))
        return
    except RuntimeError as e:
        print(f"guest: {e}", flush=True)
    subprocess.run(["bash", str(ROOT / "scripts" / "qnx_scene.sh"), scene], check=True, cwd=ROOT)
    time.sleep(2.0)


def guest(action: str, env_extra: dict[str, str]) -> None:
    how = "sup" if env_extra else os.environ.get("SPOTON_SUPERVISOR", "slm")
    subprocess.run(["bash", str(ROOT / "scripts" / "qnx_ctl.sh"), action, how], check=True,
                   env=dict(os.environ, **env_extra), cwd=ROOT)
    time.sleep(2.0)


def run_name(exp: Exp, profile: str, seed: int, rep: int) -> str:
    parts = [exp.id]
    if exp.variant:
        parts.append(exp.variant)
    parts += [profile, f"s{seed}"]
    if not exp.vary_seed:
        parts.append(f"r{rep}")
    return "-".join(parts)


def testbed_failed(run_dir: Path) -> dict | None:
    """The measurements of a recording that failed a check of the test bed, by the name
    of the check ("clocks", "truth_frame"), else None."""
    try:
        metrics = json.loads((run_dir / "metrics.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None             # no result at all: that is a failed run, not a test bed matter
    bad = {}
    clocks = (metrics.get("timing") or {}).get("clocks")
    if clocks is not None and not clocks.get("ok", False):
        bad["clocks"] = clocks
    frame = metrics.get("truth_frame")
    if frame is not None and frame.get("ok") is False:      # None: too few detections to tell
        bad["truth_frame"] = frame
    return bad or None


def discard(run_dir: Path, bad: dict, out_dir: Path) -> None:
    """Move a recording aside and add it to the list that the summary shows."""
    aside = run_dir.parent.parent / "runs_discarded"
    aside.mkdir(parents=True, exist_ok=True)
    moved = aside / f"{run_dir.name}-{time.strftime('%Y%m%d-%H%M%S')}"
    shutil.move(str(run_dir), str(moved))
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / "discarded.json"
    rows = json.loads(path.read_text(encoding="utf-8")) if path.exists() else []
    rows.append({"run": run_dir.name, "kept_as": moved.name, **bad})
    path.write_text(json.dumps(rows, indent=2), encoding="utf-8")
    print(f"=== {run_dir.name}: the test bed did not hold ({json.dumps(bad)}); "
          f"recording moved to {moved}", flush=True)


def run_e9(runs_dir: Path, out_dir: Path) -> None:
    from spoton.evaluator import evaluate_run

    base = runs_dir / E9_BASE
    if not (base / "run.yaml").exists():
        print(f"E9: base run {E9_BASE} not found (run the core suite first)")
        return
    import yaml

    plant = yaml.safe_load((base / "run.yaml").read_text(encoding="utf-8"))["config"]["plant"]
    rows = {}
    for label, change in E9_CASES.items():
        override = {}
        for key, (op, value) in change.items():
            override[key] = {"x": plant[key] * value, "+": plant[key] + value, "=": value}[op]
        m = evaluate_run(base, write=False, plant_override=override)
        b = m["banks"]["full"]
        rows[label] = {"plant": override, "target": m.get("target"), "hit_rate": b["hit_rate"],
                       "edge_err_on_cm": b["edge_err_on_cm"],
                       "edge_err_off_cm": b["edge_err_off_cm"],
                       "edge_err_on_est_cm": b.get("edge_err_on_est_cm"),
                       "edge_err_off_est_cm": b.get("edge_err_off_est_cm"),
                       "center_err_cm": b["center_err_cm"]}
        print(f"E9 {label:16s} hit {b['hit_rate']}  centre p95 {b['center_err_cm']['p95_abs']} cm")
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "e9_calibration.json").write_text(json.dumps(rows, indent=2), encoding="utf-8")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--scene", choices=tuple(SCENES), default="drone")
    ap.add_argument("--suite", choices=("core", "faults", "all"), default="core")
    ap.add_argument("--only", action="append", default=[], metavar="ID", help="e.g. E6")
    ap.add_argument("--target", choices=("qnx", "refsched"), default="qnx")
    ap.add_argument("--reps", type=int, default=0, help="override the repetitions")
    ap.add_argument("--runs-dir", default=None, help="default experiments/runs[_sorter]")
    ap.add_argument("--out", default=None, help="default experiments/summary[_sorter]")
    ap.add_argument("--force", action="store_true", help="repeat runs that already have metrics")
    ap.add_argument("--pause", type=float, default=3.0, help="seconds between runs")
    ap.add_argument("--clock-check", choices=("enforce", "warn", "skip"), default="enforce",
                    help="passed to every flight (scripts/run_demo.sh)")
    ap.add_argument("--max-busy", type=float, default=0.5,
                    help="before each run, wait until less than this fraction of the host's "
                         "CPU time is busy (0: do not wait)")
    ap.add_argument("--list", action="store_true")
    args = ap.parse_args()

    config, experiments, core, runs_name, out_name = SCENES[args.scene]
    wanted = [e for e in experiments
              if (e.id in args.only if args.only
                  else args.suite == "all" or (e.id in core) == (args.suite == "core"))]
    do_e9 = args.scene == "drone" and (
        "E9" in args.only or (not args.only and args.suite in ("faults", "all")))
    if args.list:
        for e in experiments:
            print(f"{e.id:4s} {e.title:55s} {', '.join(e.profiles)}  x{e.reps}"
                  f"{'  [guest]' if e.needs_guest else ''}")
        if args.scene == "drone":
            print(f"E9   calibration error (re-evaluates {E9_BASE})")
        return

    runs_dir = Path(args.runs_dir or ROOT / "experiments" / runs_name).resolve()
    args.out = str(Path(args.out or ROOT / "experiments" / out_name).resolve())
    if args.target == "qnx":
        guest_scene(args.scene, config)
    failed: list[str] = []
    done = skipped = 0
    try:
        done, skipped = run_all(args, wanted, config, runs_dir, failed)
    finally:
        if args.target == "qnx" and args.scene != "drone":
            guest_scene("drone", None)      # leave the guest as the drone scene expects it

    if do_e9:
        run_e9(runs_dir, Path(args.out))
    print(f"runs: {done} done, {skipped} already there, {len(failed)} failed {failed or ''}")
    subprocess.run([sys.executable, "-m", "spoton.report", "--runs-dir", str(runs_dir),
                    "--out", args.out], cwd=ROOT,
                   env=dict(os.environ, PYTHONPATH=str(ROOT / "host")))
    sys.exit(1 if failed else 0)


def host_busy(seconds: float) -> float:
    """The fraction of the host's CPU time that was busy over the next few seconds."""
    def sample() -> tuple[int, int]:
        with open("/proc/stat", encoding="ascii") as f:
            v = [int(x) for x in f.readline().split()[1:9]]    # user .. steal
        return sum(v), v[3] + v[4]                               # all, idle + iowait
    total0, idle0 = sample()
    time.sleep(seconds)
    total1, idle1 = sample()
    return 1.0 - (idle1 - idle0) / max(total1 - total0, 1)


def wait_for_quiet_host(limit: float) -> None:
    """Hold the next run while other work keeps the host busy: the guest's virtual CPUs and
    the host-side simulators share its cores, and a busy host delays them."""
    if limit <= 0:
        return
    busy, waited = host_busy(3.0), 3
    if busy < limit:
        return
    print(f"host CPUs {busy:.0%} busy (limit {limit:.0%}): waiting", flush=True)
    while busy >= limit:
        busy = host_busy(10.0)
        waited += 10
    print(f"host CPUs {busy:.0%} busy after {waited} s", flush=True)


def run_all(args: argparse.Namespace, wanted: list[Exp], config: str | None, runs_dir: Path,
            failed: list[str]) -> tuple[int, int]:
    """Fly every run of the wanted experiments that has no result yet."""
    done = skipped = 0
    for exp in wanted:
        if exp.needs_guest and args.target != "qnx":
            print(f"skip {exp.id} {exp.title}: needs the QNX guest")
            continue
        if exp.guest_env and args.target == "qnx":
            guest("restart", exp.guest_env)
        try:
            for profile in exp.profiles:
                for rep in range(1, (args.reps or exp.reps) + 1):
                    seed = rep if exp.vary_seed else 1
                    name = run_name(exp, profile, seed, rep)
                    if (runs_dir / name / "metrics.json").exists() and not args.force:
                        skipped += 1
                        continue
                    cmd = ["bash", str(ROOT / "scripts" / "run_demo.sh"), "--profile", profile,
                           "--seed", str(seed), "--target", args.target, "--name", name,
                           "--runs-dir", str(runs_dir), "--tag", f"exp={exp.id}",
                           "--tag", f"variant={exp.variant or 'base'}", "--tag", f"rep={rep}",
                           "--clock-check", args.clock_check]
                    if config:
                        cmd += ["--config", str(ROOT / config)]
                    for hook in exp.hooks:
                        cmd += ["--hook", hook]
                    if exp.fallback:
                        cmd += ["--fallback", exp.fallback]
                    for attempt in range(1 + TESTBED_RETRIES):
                        wait_for_quiet_host(args.max_busy)
                        print(f"=== {name}: {exp.title}" + (f" (flight {attempt + 1})"
                                                              if attempt else ""), flush=True)
                        rc = subprocess.run(cmd, cwd=ROOT).returncode
                        bad = (testbed_failed(runs_dir / name)
                               if args.target == "qnx" and args.clock_check == "enforce" else None)
                        if bad is None:
                            break
                        discard(runs_dir / name, bad, Path(args.out))
                        rc = 1
                        time.sleep(args.pause)
                    if rc != 0:
                        failed.append(name)
                    else:
                        done += 1
                    time.sleep(args.pause)
        finally:
            if exp.guest_env and args.target == "qnx":
                guest("restart", {})   # back to the normal configuration
    return done, skipped


if __name__ == "__main__":
    main()
