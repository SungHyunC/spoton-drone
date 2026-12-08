"""Run one complete flight: PX4 -> relay -> perception -> recorder -> mission -> evaluation.

--target qnx       the spray scheduler runs on the QNX guest (the real system; default)
--target refsched  the host reference scheduler stands in for the guest (development only)

With the sorter scene's configuration (--config config/sorter.yaml) the belt simulator
(spoton.beltsim) takes PX4's place and the "flight" is one pass of the belt. Every
child process gets the same configuration (SPOTON_CONFIG). On the guest the processes
must run with the same scene: scripts/qnx_scene.sh switches it, and the runner checks
the guest's spoton.conf before it starts.

Usage: python -m spoton.runner --profile const5 [--target refsched] [--seed 1]
"""

from __future__ import annotations

import argparse
import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

from . import clockcheck
from .config import REPO_ROOT, config_path, field_name_for_seed, load_config, scene_name
from .evaluator import evaluate_run, summary_line
from .field import ensure_field
from .guestconf import guest_conf, parse_conf

REFSCHED_MAV_PORT = 14650


class Procs:
    """Child processes with logs in the run directory; stopped in reverse order."""

    def __init__(self, log_dir: Path) -> None:
        self.log_dir = log_dir
        self.log_dir.mkdir(parents=True, exist_ok=True)
        self.items: list[tuple[str, subprocess.Popen[bytes]]] = []

    def start(self, name: str, module: str, *args: str) -> subprocess.Popen[bytes]:
        log = open(self.log_dir / f"{name}.log", "wb")
        env = dict(os.environ, PYTHONPATH=str(REPO_ROOT / "host"), PYTHONUNBUFFERED="1")
        proc = subprocess.Popen([sys.executable, "-m", module, *args], stdout=log,
                                stderr=subprocess.STDOUT, env=env, cwd=REPO_ROOT)
        self.items.append((name, proc))
        return proc

    def check(self) -> None:
        for name, proc in self.items:
            if proc.poll() is not None:
                tail = (self.log_dir / f"{name}.log").read_text(errors="replace")[-1500:]
                raise RuntimeError(f"{name} exited with code {proc.returncode}:\n{tail}")

    def stop(self, name: str | None = None) -> None:
        for item in reversed(list(self.items)):
            if name is not None and item[0] != name:
                continue
            proc = item[1]
            if proc.poll() is None:
                proc.send_signal(signal.SIGTERM)
                try:
                    proc.wait(timeout=8)
                except subprocess.TimeoutExpired:
                    proc.kill()
            self.items.remove(item)


def px4(action: str, log_dir: Path) -> None:
    env = dict(os.environ, SPOTON_LOG_DIR=str(log_dir))
    subprocess.run(["bash", str(REPO_ROOT / "scripts" / "px4_sih.sh"), action], check=True, env=env)


def check_clocks(cfg: dict[str, Any], run_dir: Path, mode: str) -> None:
    """Pre-flight check of the test bed's clocks (spoton.clockcheck), kept with the run."""
    ok, result, lines = clockcheck.check(cfg, guest=True)
    result["mode"] = mode
    for line in lines:
        print(line, flush=True)
    (run_dir / "clock_check.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    if not ok and mode == "enforce":
        raise RuntimeError("the clocks of the test bed are not steady, see above "
                           "(--clock-check warn flies anyway and marks the run)")


def check_guest_conf(cfg: dict[str, Any]) -> None:
    """The guest's processes read /data/spoton/spoton.conf when they start. Refuse to fly
    when that file does not hold what this configuration generates (another scene, or a
    configuration changed since the last deploy). The addresses are left out: the deploy
    script fills them in."""
    proc = subprocess.run(["bash", str(REPO_ROOT / "scripts" / "qnx_ctl.sh"), "conf"],
                          capture_output=True, text=True, cwd=REPO_ROOT)
    if proc.returncode != 0:
        raise RuntimeError(f"could not read the guest's spoton.conf: {proc.stderr.strip()[-300:]}")
    on_guest = parse_conf(proc.stdout)
    wanted = parse_conf(guest_conf(cfg))
    differ = sorted(k for k, v in wanted.items()
                    if k not in ("network.guest_ip", "network.host_ip") and on_guest.get(k) != v)
    if differ:
        scene = scene_name(cfg)
        raise RuntimeError(
            f"the guest runs another configuration than this {scene} scene ({len(differ)} keys "
            f"differ, e.g. {', '.join(differ[:4])}): run scripts/qnx_scene.sh {scene}")


def run_once(args: argparse.Namespace) -> dict[str, Any]:
    if args.config:
        # the children (relay, recorder, perception, mission, belt) read it from here
        os.environ["SPOTON_CONFIG"] = str(config_path(args.config))
    cfg = load_config(args.config)
    sorter = scene_name(cfg) == "sorter"
    seed = args.seed if args.seed is not None else int(cfg["run"]["seed"])
    profile = args.profile or cfg["run"]["profile"]
    if profile not in cfg["mission"]["profiles"]:
        raise RuntimeError(f"unknown profile '{profile}', choose from "
                           f"{', '.join(cfg['mission']['profiles'])}")
    field_name = args.field or field_name_for_seed(cfg, seed)
    ensure_field(cfg, field_name, seed)

    stamp = time.strftime("%Y%m%d-%H%M%S")
    name = args.name or f"{stamp}-{profile}-s{seed}" + (f"-{args.label}" if args.label else "")
    run_dir = Path(args.runs_dir).resolve() / name   # PX4 is started from its own directory
    log_dir = run_dir / "logs"
    # a result of an earlier flight in this directory must not pass for this one's
    (run_dir / "metrics.json").unlink(missing_ok=True)
    run_num = int(time.time()) & 0x7FFFFFFF
    procs = Procs(log_dir)

    guest_ip = args.guest_ip or cfg["network"]["guest_ip"]
    relay_args = ["-v"]
    if args.target == "refsched":
        guest_ip = "127.0.0.1"
        relay_args += ["--guest-port", str(REFSCHED_MAV_PORT)]
    relay_args += ["--guest-ip", guest_ip]
    if args.delay_ms:
        relay_args += ["--delay-ms", str(args.delay_ms)]

    rerun_args: list[str] = []
    if args.rerun == "connect":
        rerun_args = ["--rerun-connect"]
    elif args.rerun == "save":
        rerun_args = ["--rerun-save"]

    print(f"run {name}: {scene_name(cfg)} scene, profile {profile}, field {field_name}, "
          f"seed {seed}, target {args.target}", flush=True)
    metrics: dict[str, Any] = {}
    if args.target == "qnx":
        check_guest_conf(cfg)
        if args.clock_check != "skip":
            check_clocks(cfg, run_dir, args.clock_check)
    try:
        if sorter:
            procs.start("belt", "spoton.beltsim", "--profile", profile)
        else:
            px4("start", log_dir)
        procs.start("relay", "spoton.mav_relay", *relay_args)
        if args.target == "refsched":
            procs.start("refsched", "spoton.refsched", "--mav-port", str(REFSCHED_MAV_PORT))
        rec_args = ["--run-dir", str(run_dir), "--run-id", str(run_num), "--profile", profile,
                    "--field", field_name, "--seed", str(seed), "--target", args.target,
                    *rerun_args]
        for tag in args.tag:
            rec_args += ["--tag", tag]
        if args.rerun == "serve":
            rec_args.append("--rerun-serve")
        procs.start("recorder", "spoton.recorder", *rec_args)
        per_args = ["--run-dir", str(run_dir), "--run-id", str(run_num), "--field", field_name,
                    "--guest-ip", guest_ip, "--recording-id", name, *rerun_args]
        if args.no_dedup:
            per_args.append("--no-dedup")
        procs.start("perception", "spoton.perception", *per_args)
        time.sleep(6.0)  # field image load, PX4 estimator convergence
        procs.check()

        mission_args = ["--profile", profile, "--run-id", str(run_num), "--run-dir", str(run_dir),
                        "--guest-ip", guest_ip]
        if args.lanes:
            mission_args += ["--lanes", str(args.lanes)]
        if args.fallback:
            mission_args += ["--fallback", args.fallback]
        for hook in args.hook:
            mission_args += ["--hook", hook]
        env = dict(os.environ, PYTHONPATH=str(REPO_ROOT / "host"), PYTHONUNBUFFERED="1")
        with open(log_dir / "mission.log", "wb") as mlog:
            mission = subprocess.Popen([sys.executable, "-m", "spoton.mission", *mission_args],
                                       stdout=mlog, stderr=subprocess.STDOUT, env=env,
                                       cwd=REPO_ROOT)
            t0 = time.monotonic()
            while mission.poll() is None:
                time.sleep(1.0)
                if time.monotonic() - t0 > args.timeout:
                    mission.kill()
                    raise RuntimeError(f"mission timed out after {args.timeout} s")
                for pname, proc in procs.items:
                    # perception may be killed on purpose by a fault hook
                    if pname != "perception" and proc.poll() is not None:
                        mission.kill()
                        procs.check()
        if mission.returncode != 0:
            tail = (log_dir / "mission.log").read_text(errors="replace")[-1500:]
            raise RuntimeError(f"mission failed with code {mission.returncode}:\n{tail}")
        time.sleep(1.5)  # last edges and status
    finally:
        procs.stop()
        if not sorter:
            try:
                px4("stop", log_dir)
            except subprocess.CalledProcessError:
                pass

    metrics = evaluate_run(run_dir)
    print(summary_line(metrics), flush=True)
    print(f"metrics: {run_dir / 'metrics.json'}", flush=True)
    return metrics


def add_run_args(ap: argparse.ArgumentParser) -> None:
    ap.add_argument("--config", default=None)
    ap.add_argument("--profile", default=None)
    ap.add_argument("--seed", type=int, default=None)
    ap.add_argument("--field", default=None)
    ap.add_argument("--target", choices=("qnx", "refsched"), default="qnx")
    ap.add_argument("--guest-ip", default=None)
    ap.add_argument("--lanes", type=int, default=0)
    ap.add_argument("--fallback", choices=("stop", "blanket"), default=None)
    ap.add_argument("--hook", action="append", default=[], metavar="LANE:FRAC:COMMAND")
    ap.add_argument("--tag", action="append", default=[], metavar="KEY=VALUE")
    ap.add_argument("--label", default="", help="suffix for the run directory name")
    ap.add_argument("--name", default=None, help="run directory name (default: timestamped)")
    ap.add_argument("--runs-dir", default=str(REPO_ROOT / "experiments" / "runs"))
    ap.add_argument("--rerun", choices=("none", "connect", "save", "serve"), default="none")
    ap.add_argument("--delay-ms", type=float, default=0.0, help="relay delay to the guest")
    ap.add_argument("--no-dedup", action="store_true")
    ap.add_argument("--timeout", type=float, default=600.0)
    ap.add_argument("--clock-check", choices=("enforce", "warn", "skip"), default="enforce",
                    help="pre-flight check of the host and guest clocks (target qnx)")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    add_run_args(ap)
    try:
        run_once(ap.parse_args())
    except RuntimeError as e:
        print(f"run failed: {e}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
