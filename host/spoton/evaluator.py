"""Score one run: where did the spray land, and did it hit the weeds?

The physics lives only here (docs/SPEC.md section 4.11). The QNX side reports valve
command edges with timestamps; this module applies the plant model
(valve lag + jitter, droplet drift) on the true trajectory and rasterises the
spray bands on a grid. The plant parameters are assumptions, not measurements.

Usage: python -m spoton.evaluator experiments/runs/<run_id>
"""

from __future__ import annotations

import argparse
import functools
import json
import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import cv2
import numpy as np
import yaml

from . import proto
from .config import nozzle_offsets_m
from .field import load_truth
from .traj import ClockMap, Traj, read_csv_dicts

OFF_TARGET_TOL_M = 0.10  # spray this far outside a weed window still counts as on target
                         # (plant.off_target_tol_m overrides it; across the track half of it)
FRAME_MATCH_M = 0.25     # truth-frame check: a detection belongs to the weed this near to it
SUBPIX_SHIFT = 4
PX4_BLOCK_NS = 0.5e9     # clock maps: one least-delayed arrival per block of this length
SCHED_BLOCK_NS = 2.0e9
# The clocks are judged from this long before the first edge: as far back as the bridge's
# clock map remembers (qnx/common/clocksync.h: 64 finished blocks of 1 s and the one it
# is filling), and one block more.
CLOCK_LEAD_NS = 66e9


@dataclass
class Interval:
    bank: int
    nozzle: int
    t_on_us: float
    t_off_us: float
    cause_on: int
    cause_off: int
    s_on_plan: float
    s_off_plan: float
    u_on: tuple[float, float]
    u_off: tuple[float, float]
    closed: bool = True
    t_on_eff_us: float = 0.0
    t_off_eff_us: float = 0.0
    off_target_s: float = 0.0
    extra: dict[str, float] = field(default_factory=dict)


def build_intervals(edges: list[dict[str, float]], t_end_us: float) -> list[Interval]:
    """Pair ON and OFF edges per bank and nozzle, in command-time order."""
    out: list[Interval] = []
    open_edge: dict[tuple[int, int], dict[str, float]] = {}
    for e in sorted(edges, key=lambda r: (r["px4_us_est"], r["qnx_ns"])):
        key = (int(e["bank"]), int(e["nozzle"]))
        if int(e["state"]) == 1:
            open_edge.setdefault(key, e)
        elif key in open_edge:
            on = open_edge.pop(key)
            out.append(Interval(key[0], key[1], on["px4_us_est"], e["px4_us_est"],
                                int(on["cause"]), int(e["cause"]), on["planned_s_m"],
                                e["planned_s_m"], (on["u_n"], on["u_e"]), (e["u_n"], e["u_e"])))
    for key, on in open_edge.items():
        out.append(Interval(key[0], key[1], on["px4_us_est"], t_end_us, int(on["cause"]),
                            proto.CAUSE_STOP, on["planned_s_m"], float("nan"),
                            (on["u_n"], on["u_e"]), (0.0, 0.0), closed=False))
    out.sort(key=lambda i: (i.bank, i.nozzle, i.t_on_us))
    return out


def count_events(edges: list[dict[str, float]], cause: int, gap_ns: float = 5e6) -> int:
    """How many times the driver closed the valves for `cause`. One such event writes
    several edges, bank after bank, a few microseconds apart."""
    times = sorted(e["qnx_ns"] for e in edges if int(e["cause"]) == cause)
    return sum(1 for i, t in enumerate(times) if i == 0 or t - times[i - 1] > gap_ns)


def clock_quality(t_local_ns: np.ndarray, t_src_ns: np.ndarray, block_ns: float,
                  lo_ns: float, hi_ns: float) -> dict[str, float] | None:
    """How evenly a remote clock ran against the host's raw clock, between two host times.

    From (host receive time, remote timestamp) pairs of a datagram stream:
      rate_ppm   the remote clock's rate, in ppm away from the host's
      wander_ms  how far the remote clock strayed from a straight line: the spread of
                 the least-delayed arrival of every block around that line. A clock
                 that stops and goes on (a simulated autopilot that stalled) shows here.
    None when the stream is too short to tell.

    Only whole blocks are judged: from lo_ns on, as many as it takes to reach hi_ns, and
    one more (a clock that falls behind inside a block shows in the next one). In a
    piece of a block the few messages there can all be late ones, or all carry a stamp
    that was a simulation step old when they left, and that would pass for a clock that
    fell behind.
    """
    t_local_ns = np.asarray(t_local_ns, dtype=np.float64)
    t_src_ns = np.asarray(t_src_ns, dtype=np.float64)
    keep = t_local_ns >= lo_ns
    t_local_ns, t_src_ns = t_local_ns[keep], t_src_ns[keep]
    if len(t_local_ns) < 10:
        return None
    t0 = float(t_local_ns.min())
    blocks = min(math.ceil((hi_ns - t0) / block_ns) + 1,           # to reach hi_ns, and one
                 int((float(t_local_ns.max()) - t0) // block_ns))  # that the stream fills
    keep = t_local_ns - t0 < blocks * block_ns
    if blocks < 4 or keep.sum() < 10:
        return None
    m = ClockMap(t_local_ns[keep], t_src_ns[keep], block=block_ns)
    return {"rate_ppm": round(-m.slope * 1e6, 1),
            "wander_ms": round(float(m.o.max() - m.o.min()) / 1e6, 3)}


def clock_window(edge_rx_ns: np.ndarray, time_sync_rx_ns: np.ndarray) -> tuple[float, float]:
    """The host times between which the test bed's clocks are judged: from CLOCK_LEAD_NS
    before the first valve edge, or from the first TIMESYNC of the recording if that came
    later, to the last edge."""
    lo, hi = float(np.min(edge_rx_ns)) - CLOCK_LEAD_NS, float(np.max(edge_rx_ns))
    if len(time_sync_rx_ns):
        lo = max(lo, float(np.min(time_sync_rx_ns)))
    return lo, hi


def counter_gain(values: list[int]) -> int:
    """What a STATUS counter gained during the recording. The counters run from the start
    of the scheduler (or of the run): they carry over from earlier flights and begin
    again at zero when the scheduler is restarted."""
    return sum(b - a if b >= a else b for a, b in zip(values, values[1:], strict=False))


class Evaluator:
    def __init__(self, run_dir: Path, plant_override: dict[str, float] | None = None) -> None:
        self.run_dir = run_dir
        self.run = yaml.safe_load((run_dir / "run.yaml").read_text(encoding="utf-8"))
        self.cfg: dict[str, Any] = self.run["config"]
        # plant_override re-evaluates a recorded flight against different "true" physics
        # (experiment E9: what if the planner's valve and drift calibration is off)
        self.plant = dict(self.cfg["plant"], **(plant_override or {}))
        self.truth_field = load_truth(self.run["field"])
        truth_csv = run_dir / "truth.csv"
        self.truth_is_estimate = False
        self.traj = Traj.from_csv(truth_csv) if truth_csv.exists() else Traj(np.zeros((0, 8)))
        if len(self.traj) < 10:
            # no ground-truth stream: fall back to the estimate and say so in the metrics
            self.traj = Traj.from_csv(run_dir / "est.csv")
            self.truth_is_estimate = True
        self.grid = float(self.plant["grid_m"])
        self.origin_n = float(self.truth_field["origin"]["n_m"])
        self.origin_e = float(self.truth_field["origin"]["e_m"])
        w_px, h_px = self.truth_field["size_px"]
        px_m = float(self.truth_field["px_m"])
        self.gw = int(round(w_px * px_m / self.grid))
        self.gh = int(round(h_px * px_m / self.grid))
        self.offsets = nozzle_offsets_m(self.cfg)
        self.band = float(self.cfg["boom"]["band_m"])
        self.x_boom = float(self.cfg["boom"]["x_boom_m"])

    @functools.cached_property
    def est(self) -> Traj:
        """The autopilot's position estimate as recorded (empty when there is none)."""
        est_csv = self.run_dir / "est.csv"
        return Traj.from_csv(est_csv) if est_csv.exists() else Traj(np.zeros((0, 8)))

    # -- geometry ---------------------------------------------------------
    def landing(self, t_us: np.ndarray, nozzle: int,
                traj: Traj | None = None) -> tuple[np.ndarray, ...]:
        """Landing point (n, e) of spray leaving `nozzle` at time t, and the boom axis.
        On the true trajectory, or on `traj` when one is given."""
        p = (self.traj if traj is None else traj).at(t_us)
        c, s = np.cos(p["yaw"]), np.sin(p["yaw"])
        y = self.offsets[nozzle]
        tau = float(self.plant["drift_tau_s"])
        n = p["n"] + c * self.x_boom - s * y + p["vn"] * tau
        e = p["e"] + s * self.x_boom + c * y + p["ve"] * tau
        return n, e, -s, c  # boom axis (body +y) in NED

    def to_grid(self, n: np.ndarray, e: np.ndarray) -> np.ndarray:
        pts = np.stack([(e - self.origin_e) / self.grid, (n - self.origin_n) / self.grid], axis=-1)
        return np.round(pts * (1 << SUBPIX_SHIFT)).astype(np.int32)

    def raster(self, mask: np.ndarray, iv: Interval) -> None:
        if iv.t_off_eff_us <= iv.t_on_eff_us:
            return
        steps = max(2, int(math.ceil((iv.t_off_eff_us - iv.t_on_eff_us) / 1000.0)) + 1)
        t = np.linspace(iv.t_on_eff_us, iv.t_off_eff_us, steps)
        n, e, bn, be = self.landing(t, iv.nozzle)
        half = self.band / 2.0
        left = self.to_grid(n - bn * half, e - be * half)
        right = self.to_grid(n + bn * half, e + be * half)
        poly = np.concatenate([left, right[::-1]])
        cv2.fillPoly(mask, [poly], 1, lineType=cv2.LINE_8, shift=SUBPIX_SHIFT)

    def disc_coverage(self, mask: np.ndarray, n: float, e: float, r: float) -> float:
        cx, cy = (e - self.origin_e) / self.grid, (n - self.origin_n) / self.grid
        rp = r / self.grid
        x0, x1 = max(0, int(cx - rp) - 1), min(self.gw, int(cx + rp) + 2)
        y0, y1 = max(0, int(cy - rp) - 1), min(self.gh, int(cy + rp) + 2)
        if x1 <= x0 or y1 <= y0:
            return 0.0
        yy, xx = np.mgrid[y0:y1, x0:x1]
        disc = (xx + 0.5 - cx) ** 2 + (yy + 0.5 - cy) ** 2 <= rp * rp
        total = int(disc.sum())
        return float(mask[y0:y1, x0:x1][disc].sum()) / total if total else 0.0

    def target_mask(self) -> np.ndarray:
        """Ground that a perfect controller would spray: for each weed, the full width of
        every nozzle band within the planner's margin of it, over the weed's along-track
        extent plus margins. Lanes run north-south, so bands are fixed east intervals."""
        mask = np.zeros((self.gh, self.gw), np.uint8)
        side = float(self.cfg["planner"]["margin_m"])
        tol = float(self.plant.get("off_target_tol_m", OFF_TARGET_TOL_M))
        margin = side + tol
        half = self.band / 2.0
        bands = [lane + off for lane in self.truth_field["lanes_e_m"] for off in self.offsets]
        for w in self.truth_field["weeds"]:
            for b in bands:
                if w["e"] + w["r"] + side <= b - half or w["e"] - w["r"] - side >= b + half:
                    continue
                x0 = int(round((b - half - tol / 2.0 - self.origin_e) / self.grid))
                x1 = int(round((b + half + tol / 2.0 - self.origin_e) / self.grid))
                y0 = int(round((w["n"] - w["r"] - margin - self.origin_n) / self.grid))
                y1 = int(round((w["n"] + w["r"] + margin - self.origin_n) / self.grid))
                mask[max(0, y0):max(0, y1), max(0, x0):max(0, x1)] = 1
        return mask

    # -- metrics ----------------------------------------------------------
    def blanket_liters(self) -> float:
        """All nozzles open whenever the vehicle is over the field at spraying speed."""
        b = self.truth_field["bounds"]
        t = np.arange(self.traj.t0, self.traj.t1, 10000.0)
        if len(t) == 0:
            return 0.0
        p = self.traj.at(t)
        speed = np.hypot(p["vn"], p["ve"])
        inside = ((p["n"] >= b["n_range_m"][0]) & (p["n"] <= b["n_range_m"][1]) &
                  (p["e"] >= b["e_range_m"][0]) & (p["e"] <= b["e_range_m"][1]) &
                  (speed >= float(self.cfg["planner"]["v_min_mps"])))
        seconds = float(inside.sum()) * 0.01
        return seconds * len(self.offsets) * float(self.plant["flow_lpm"]) / 60.0

    def edge_errors(self, ivs: list[Interval]) -> dict[str, Any]:
        """Where the edges of the sprayed strips landed, against the planned coordinates.

        edge_err_{on,off}_cm      on the true trajectory (the simulator's ground truth).
                                  The plan is made in the frame of the autopilot's
                                  position estimate, so the error of that estimate is in
                                  here as well.
        edge_err_{on,off}_est_cm  the same landing model on the recorded estimate, the
                                  frame the plan was made in. What is left is what the
                                  scheduler and the valve contribute: clock alignment,
                                  extrapolation and tick; valve lag and jitter.
        center_err_cm             ground truth only, see center_errors().

        Signed, in cm along the track, positive = late.
        """
        def stats(v: list[float]) -> dict[str, float | int | None]:
            if not v:
                return {"count": 0, "median": None, "p95_abs": None, "mean": None}
            a = np.array(v)
            return {"count": len(v), "median": round(float(np.median(a)), 2),
                    "p95_abs": round(float(np.percentile(np.abs(a), 95)), 2),
                    "mean": round(float(a.mean()), 2)}

        def along(t_us: float, nozzle: int, u: tuple[float, float], traj: Traj) -> float:
            n, e, _, _ = self.landing(np.array([t_us]), nozzle, traj)
            return float(n[0] * u[0] + e[0] * u[1])

        frames = {"": self.traj}
        if not self.truth_is_estimate and len(self.est) >= 10:
            frames["_est"] = self.est
        out: dict[str, Any] = {}
        for suffix, traj in frames.items():
            on_err, off_err = [], []
            for iv in ivs:
                if iv.cause_on == proto.CAUSE_PLAN and math.isfinite(iv.s_on_plan):
                    on_err.append(
                        (along(iv.t_on_eff_us, iv.nozzle, iv.u_on, traj) - iv.s_on_plan) * 100.0)
                if iv.closed and iv.cause_off == proto.CAUSE_PLAN and math.isfinite(iv.s_off_plan):
                    off_err.append(
                        (along(iv.t_off_eff_us, iv.nozzle, iv.u_off, traj) - iv.s_off_plan) * 100.0)
            out[f"edge_err_on{suffix}_cm"] = stats(on_err)
            out[f"edge_err_off{suffix}_cm"] = stats(off_err)
        out["center_err_cm"] = stats(self.center_errors(ivs))
        return out

    def center_errors(self, ivs: list[Interval]) -> list[float]:
        """Along-track offset of each sprayed strip from the weeds under it, in cm.

        Ground truth only: where the spray really landed against where the weeds really
        are. Unlike the edge errors it does not depend on the frame the plan was made in,
        so an offset of the position estimate that is common to seeing and spraying a
        weed does not show up here. Positive = sprayed strip is ahead of the weeds.
        """
        weeds = self.truth_field["weeds"]
        if not weeds:
            return []
        wn = np.array([w["n"] for w in weeds])
        we = np.array([w["e"] for w in weeds])
        wr = np.array([w["r"] for w in weeds])
        half = self.band / 2.0
        out: list[float] = []
        for iv in ivs:
            if not iv.closed or (iv.cause_on, iv.cause_off) != (proto.CAUSE_PLAN, proto.CAUSE_PLAN):
                continue
            n, e, _, _ = self.landing(np.array([iv.t_on_eff_us, iv.t_off_eff_us]), iv.nozzle)
            u = np.array([n[1] - n[0], e[1] - e[0]])
            length = float(np.hypot(u[0], u[1]))
            if length < 1e-3:
                continue
            u /= length
            along = (wn - n[0]) * u[0] + (we - e[0]) * u[1]
            cross = -(wn - n[0]) * u[1] + (we - e[0]) * u[0]
            under = ((np.abs(cross) < half + wr) & (along + wr > -0.10) &
                     (along - wr < length + 0.10))
            if not under.any():
                continue
            lo = float((along - wr)[under].min())
            hi = float((along + wr)[under].max())
            out.append((length / 2.0 - (lo + hi) / 2.0) * 100.0)
        return out

    def command_agreement(self, ivs: list[Interval]) -> dict[str, Any] | None:
        """Mode full: did every planned command leave where the plan says it should?

        The planner's rule (qnx/spraysched/plan.c, edge_due) is: command an edge when the
        spray of a command issued now would land on the planned coordinate, by the
        planner's own model (calibrated valve lag and drift, the position estimate
        carried on at its velocity). This repeats that computation offline for every
        planned edge, with the recorded estimate at the time the valve driver stamped the
        edge, and returns the distance to the planned coordinate. It contains no plant
        randomness and no estimator error: what is left is the scheduler's own timing
        (clock mapping, telemetry extrapolation, the tick). Edges that valve protection
        moved on purpose (min_on, min_off) are counted apart.
        """
        est = self.est
        if len(est) < 10:
            return None
        pl = self.cfg["planner"]
        tau = float(pl["drift_tau_s"])
        slack_us = 2.0 * float(pl["tick_ms"]) * 1000.0
        min_on_us = float(pl["min_on_s"]) * 1e6 + slack_us
        min_off_us = float(pl["min_off_s"]) * 1e6 + slack_us

        def landing_s(t_us: float, nozzle: int, u: tuple[float, float], lag_s: float) -> float:
            p = est.at(np.array([t_us]))
            c, s = float(np.cos(p["yaw"][0])), float(np.sin(p["yaw"][0]))
            y = self.offsets[nozzle]
            n = float(p["n"][0]) + c * self.x_boom - s * y
            e = float(p["e"][0]) + s * self.x_boom + c * y
            v_al = float(p["vn"][0]) * u[0] + float(p["ve"][0]) * u[1]
            return n * u[0] + e * u[1] + v_al * (lag_s + tau)

        err: list[float] = []
        held = 0
        last_off: dict[int, float] = {}
        for iv in sorted(ivs, key=lambda i: (i.nozzle, i.t_on_us)):
            if iv.cause_on == proto.CAUSE_PLAN and math.isfinite(iv.s_on_plan):
                if iv.t_on_us - last_off.get(iv.nozzle, -math.inf) < min_off_us:
                    held += 1       # opened late: the valve was resting after its last close
                else:
                    err.append(landing_s(iv.t_on_us, iv.nozzle, iv.u_on,
                                         float(pl["lag_open_s"])) - iv.s_on_plan)
            if iv.closed and iv.cause_off == proto.CAUSE_PLAN and math.isfinite(iv.s_off_plan):
                if iv.t_off_us - iv.t_on_us < min_on_us:
                    held += 1       # closed late: kept open for the minimum on-time
                else:
                    err.append(landing_s(iv.t_off_us, iv.nozzle, iv.u_off,
                                         float(pl["lag_close_s"])) - iv.s_off_plan)
            if iv.closed:
                last_off[iv.nozzle] = iv.t_off_us
        if not err:
            return {"count": 0, "held_by_valve_protection": held}
        a = np.array(err) * 100.0
        return {"count": len(err), "held_by_valve_protection": held,
                "median": round(float(np.median(a)), 2),
                "p95_abs": round(float(np.percentile(np.abs(a), 95)), 2),
                "max_abs": round(float(np.abs(a).max()), 2)}

    def evaluate_bank(self, bank: int, ivs: list[Interval], target: np.ndarray,
                      blanket_l: float) -> dict[str, Any]:
        mask = np.zeros((self.gh, self.gw), np.uint8)
        seconds = 0.0
        stuck_ms = 0.0
        for iv in ivs:
            self.raster(mask, iv)
            seconds += max(0.0, iv.t_off_eff_us - iv.t_on_eff_us) / 1e6
            if iv.cause_off in (proto.CAUSE_WATCHDOG, proto.CAUSE_RESTART, proto.CAUSE_CTRL_GONE):
                # time this interval kept spraying ground that no weed window asked for
                one = np.zeros_like(mask)
                self.raster(one, iv)
                area = float(((one == 1) & (target == 0)).sum()) * self.grid * self.grid
                p = self.traj.at(np.array([(iv.t_on_eff_us + iv.t_off_eff_us) / 2.0]))
                speed = float(np.hypot(p["vn"], p["ve"])[0])
                if speed > 0.1:
                    stuck_ms += area / self.band / speed * 1000.0

        weeds = self.truth_field["weeds"]
        cover = [self.disc_coverage(mask, w["n"], w["e"], w["r"]) for w in weeds]
        thr = float(self.plant["hit_threshold"])
        hits = sum(c >= thr for c in cover)
        crop_thr = float(self.plant["crop_hit_threshold"])
        crop_hits = sum(self.disc_coverage(mask, c["n"], c["e"], c["r"]) >= crop_thr
                        for c in self.truth_field["crops"])
        liters = seconds * float(self.plant["flow_lpm"]) / 60.0
        off_target_m2 = float(((mask == 1) & (target == 0)).sum()) * self.grid * self.grid
        out: dict[str, Any] = {
            "mode": self.cfg["boom"]["banks"][bank],
            "weeds": len(weeds),
            "hits": int(hits),
            "hit_rate": round(hits / len(weeds), 4) if weeds else None,
            "mean_coverage": round(float(np.mean(cover)), 4) if cover else None,
            "missed_weed_ids": [w["id"] for w, c in zip(weeds, cover, strict=True) if c < thr],
            "intervals": len(ivs),
            "open_s": round(seconds, 3),
            "liters": round(liters, 4),
            "savings_vs_blanket": round(1.0 - liters / blanket_l, 4) if blanket_l > 0 else None,
            "crops": len(self.truth_field["crops"]),
            "crop_hits": int(crop_hits),
            "unplanned_spray_m": round(off_target_m2 / self.band, 3),
            "stuck_open_ms": round(stuck_ms, 1),
        }
        out.update(self.edge_errors(ivs))
        self.last_mask = mask
        return out

    def perception_metrics(self) -> dict[str, Any]:
        dets = read_csv_dicts(self.run_dir / "det.csv")
        weeds = self.truth_field["weeds"]
        if not dets or not weeds:
            return {"detections": len(dets), "det_recall": None, "det_precision": None,
                    "det_center_err_cm": None}
        wn = np.array([w["n"] for w in weeds])
        we = np.array([w["e"] for w in weeds])
        wr = np.array([w["r"] for w in weeds])
        seen = np.zeros(len(weeds), bool)
        errs, matched = [], 0
        for d in dets:
            dist = np.hypot(wn - d["n"], we - d["e"])
            i = int(np.argmin(dist))
            if dist[i] <= max(float(wr[i]), 0.10):
                matched += 1
                seen[i] = True
                errs.append(float(dist[i]) * 100.0)
        return {
            "detections": len(dets),
            "det_recall": round(float(seen.mean()), 4),
            "det_precision": round(matched / len(dets), 4),
            "det_center_err_cm": ({"median": round(float(np.median(errs)), 2),
                                   "p95": round(float(np.percentile(errs, 95)), 2)}
                                  if errs else None),
            "undetected_weed_ids": [w["id"] for w, s in zip(weeds, seen, strict=True) if not s],
        }

    def truth_frame(self) -> dict[str, Any] | None:
        """Do perception and this evaluation place the ground truth in one frame?

        Perception renders every camera frame at the true pose and converts what the
        detector finds with the estimated pose of the same instant. A weed is therefore
        reported where it is, moved by the error of the estimate at that instant:
        reported - true weed = estimate - truth of the vehicle. Averaged over a flight,
        what is left of that equation is an offset between the frame in which perception
        held the true pose and the frame of truth.csv. Both are made from the same
        messages (mavio.TeeLink), so it should be zero. When it is not, the camera
        showed the weeds somewhere else than this evaluation looks for them, and the
        flight says nothing about SpotOn. None when there is nothing to compare.
        """
        lim = self.cfg.get("framecheck", {})
        dets = read_csv_dicts(self.run_dir / "det.csv")
        weeds = self.truth_field["weeds"]
        if self.truth_is_estimate or len(self.est) < 10 or not dets or not weeds:
            return None
        wn = np.array([w["n"] for w in weeds])
        we = np.array([w["e"] for w in weeds])
        rows = []
        for d in dets:
            dist = np.hypot(wn - d["n"], we - d["e"])
            i = int(np.argmin(dist))
            if dist[i] <= FRAME_MATCH_M:
                rows.append((d["capture_px4_us"], d["n"] - wn[i], d["e"] - we[i]))
        out: dict[str, Any] = {"detections": len(rows), "north_cm": None, "east_cm": None,
                               "limit_cm": float(lim.get("max_offset_cm", 1.5)), "ok": None}
        if len(rows) < int(lim.get("min_detections", 20)):
            return out          # too few to tell (the detector was killed early, say)
        a = np.array(rows)
        truth, est = self.traj.at(a[:, 0]), self.est.at(a[:, 0])
        north = float(np.mean(a[:, 1] - (est["n"] - truth["n"]))) * 100.0
        east = float(np.mean(a[:, 2] - (est["e"] - truth["e"]))) * 100.0
        out.update(north_cm=round(north, 2), east_cm=round(east, 2),
                   ok=bool(max(abs(north), abs(east)) <= out["limit_cm"]))
        return out

    def self_diagnostics(self) -> dict[str, Any]:
        """SpotOn's own counters from the STATUS stream, plus the safety invariant."""
        rows = read_csv_dicts(self.run_dir / "status.csv")
        if not rows:
            return {"status_rows": 0}
        pl = self.cfg["planner"]
        limit_ms = float(pl["tel_timeout_ms"]) + float(pl["tick_ms"])
        t = np.array([r["qnx_ns"] for r in rows]) / 1e6
        dt = np.diff(t, prepend=t[0])
        dt = np.where((dt < 0) | (dt > 1000.0), 0.0, dt)  # a restart resets nothing but be safe
        failsafe = np.array([r["failsafe"] for r in rows])
        advisory = np.array([r["advisory"] for r in rows])
        # Invariant (SPEC section 8): no valve open while telemetry is stale, unless the
        # operator chose the blanket fallback.
        violations = sum(1 for r in rows if int(r["fallback"]) != proto.FALLBACK_BLANKET
                         and r["tel_age_ms"] > limit_ms and int(r["out0"]) != 0)

        def counted(key: str) -> int:
            return counter_gain([int(r[key]) for r in rows])

        return {
            "status_rows": len(rows),
            "overruns": counted("overruns"),
            "det_rx": counted("det_rx"),
            "det_bad": counted("det_bad"),
            "det_dropped": counted("det_dropped"),
            "windows_late": counted("windows_late"),
            "windows_missed": counted("windows_missed"),
            "boom_restarts": counted("boom_restarts"),
            "boom_down_ms": counted("boom_down_ms"),
            "failsafe_ms": {name: round(float(dt[failsafe == i].sum()), 1)
                            for i, name in enumerate(proto.FAILSAFE_NAMES) if i > 0},
            "advisory_ms": round(float(dt[advisory != 0].sum()), 1),
            "invariant_violations": int(violations),
        }

    def retime_edges(self, edges: list[dict[str, float]]) -> dict[str, Any]:
        """Put every edge on the PX4 clock without using the scheduler's own estimate.

        scheduler clock -> host clock from the arrival of EDGE/STATUS datagrams, and host
        clock -> PX4 clock from the arrival of PX4's time-stamped messages at the recorder:
        TIMESYNC, which PX4 stamps as it sends it, and the ground-truth stream, whose
        stamp can be one simulation step old when the message leaves. Both can only
        arrive late, never early, so the map is the floor under all of them. The
        scheduler's estimate (px4_us_est) is kept only to report how far off it was.
        """
        clock = read_csv_dicts(self.run_dir / "clock.csv")
        status = read_csv_dicts(self.run_dir / "status.csv")
        if len(clock) < 100 or not edges:
            return {"edge_time_source": "scheduler estimate (no clock.csv)"}
        px4 = np.array([(r["host_rx_ns"], r["px4_us"] * 1000.0) for r in clock])
        sent = np.array([r.get("sent", 0.0) for r in clock]) > 0
        host_px4 = ClockMap(px4[:, 0], px4[:, 1], block=PX4_BLOCK_NS)
        arr = np.array([(r["host_rx_ns"], r["qnx_ns"]) for r in (*status, *edges)])
        host_sched = ClockMap(arr[:, 0], arr[:, 1], block=SCHED_BLOCK_NS)
        qnx = np.array([e["qnx_ns"] for e in edges])
        edge_rx = np.array([e["host_rx_ns"] for e in edges])
        host_ns = qnx + host_sched.offset(edge_rx)
        px4_us = host_px4.to_src(host_ns) / 1000.0
        diff_ms = (np.array([e["px4_us_est"] for e in edges]) - px4_us) / 1000.0
        for e, t in zip(edges, px4_us, strict=True):
            e["px4_us_est"] = float(t)
        # The test bed's clocks while the valves were being commanded, and before that for
        # as long as the bridge's clock map remembers. If PX4's clock falls behind in that
        # time and stays behind, the bridge cannot tell it from a link that became slower,
        # and the scheduler's clock offset stays wrong by that much until the blocks from
        # before have left the map. The map starts over at the first TIMESYNC after a
        # time without them, so nothing before the first one in the recording counts.
        lo, hi = clock_window(edge_rx, px4[sent, 0])
        lim = self.cfg.get("clockcheck", {})
        clocks: dict[str, Any] = {
            "against": "host CLOCK_MONOTONIC_RAW",
            "window_s": round((hi - lo) / 1e9, 1),
            "px4": clock_quality(px4[:, 0], px4[:, 1], PX4_BLOCK_NS, lo, hi),
            "sched": clock_quality(arr[:, 0], arr[:, 1], SCHED_BLOCK_NS, lo, hi),
        }
        # How often PX4's own send stamps arrived. Without them a block in which every
        # ground-truth message left one step late would pass for a clock that stalled,
        # and the scheduler's bridge would be aligning its clock with aged samples.
        in_window = (px4[:, 0] >= lo) & (px4[:, 0] <= hi)
        clocks["px4_time_sync_hz"] = round(
            float((sent & in_window).sum()) / max((hi - lo) / 1e9, 1e-9), 1)
        p = clocks["px4"]
        # Only the autopilot's simulated clock is judged here. The scheduler's clock
        # is judged before the flight (clockcheck.py): under the fault experiments its
        # datagrams are delayed on purpose, which this measure cannot tell from wander.
        clocks["ok"] = bool(
            p is not None
            and abs(p["rate_ppm"]) <= float(lim.get("px4_max_ppm", 200.0))
            and p["wander_ms"] <= float(lim.get("px4_max_wander_ms", 2.0))
            and clocks["px4_time_sync_hz"] >= float(lim.get("px4_min_time_sync_hz", 2.0)))
        return {
            "edge_time_source": "recorder clock map",
            "clocks": clocks,
            "sched_clock_est_err_ms": {
                "median": round(float(np.median(diff_ms)), 3),
                "p95_abs": round(float(np.percentile(np.abs(diff_ms), 95)), 3),
            },
        }

    def evaluate(self) -> dict[str, Any]:
        edges = read_csv_dicts(self.run_dir / "edges.csv")
        # A restarted bridge reads the driver's edge ring from its start again: keep
        # one copy of each edge.
        unique: dict[tuple[float, int, int, int], dict[str, float]] = {}
        for e in edges:
            unique.setdefault((e["qnx_ns"], int(e["bank"]), int(e["nozzle"]), int(e["state"])), e)
        duplicates = len(edges) - len(unique)
        edges = list(unique.values())
        # It also sends edges of earlier flights that are still in the ring: drop what
        # happened before this recording started (first STATUS datagram).
        status = read_csv_dicts(self.run_dir / "status.csv")
        t_first = min((r["qnx_ns"] for r in status), default=0.0) - 1e9
        stale = sum(1 for e in edges if e["qnx_ns"] < t_first)
        edges = [e for e in edges if e["qnx_ns"] >= t_first]
        timing = self.retime_edges(edges)
        timing["duplicate_edges_dropped"] = duplicates
        timing["stale_edges_dropped"] = stale
        # Watchdog edges carry the scheduler's silence in ms (qnx/common/boom_api.h).
        wd = [e["planned_s_m"] for e in edges if int(e["cause"]) == proto.CAUSE_WATCHDOG]
        timing["watchdog_trips"] = count_events(edges, proto.CAUSE_WATCHDOG)
        timing["watchdog_silence_ms_max"] = round(max(wd), 2) if wd else None
        timing["watchdog_ms"] = float(self.cfg["boom"]["watchdog_ms"])
        # The driver closed the valves because the scheduler's connection went away.
        timing["ctrl_gone_closes"] = count_events(edges, proto.CAUSE_CTRL_GONE)
        check = self.run_dir / "clock_check.json"    # pre-flight result (spoton.clockcheck)
        if check.exists():
            timing["clock_check"] = json.loads(check.read_text(encoding="utf-8"))
        ivs = build_intervals(edges, self.traj.t1)
        modes = list(self.cfg["boom"]["banks"])
        if "full" in modes and timing["edge_time_source"] == "recorder clock map":
            # commanded edges of SpotOn's own mode against the plan, in cm along the track
            timing["full_cmd_vs_plan_cm"] = self.command_agreement(
                [i for i in ivs if i.bank == modes.index("full")])
        rng = np.random.default_rng(int(self.run.get("seed", 0)) + 1000)
        jitter = float(self.plant["jitter_s"])
        # Paired comparison: the same window on the same nozzle gets the same valve
        # jitter in every bank, so banks differ only by their trigger.
        draws: dict[tuple[int, int, int], tuple[float, float]] = {}
        seq: dict[tuple[int, int], int] = {}
        for iv in ivs:
            k = seq.get((iv.bank, iv.nozzle), 0)
            seq[(iv.bank, iv.nozzle)] = k + 1
            if (iv.nozzle, k, 0) not in draws:
                draws[(iv.nozzle, k, 0)] = (float(rng.normal(0, jitter)),
                                            float(rng.normal(0, jitter)))
            e1, e2 = draws[(iv.nozzle, k, 0)]
            iv.t_on_eff_us = iv.t_on_us + (float(self.plant["lag_open_s"]) + e1) * 1e6
            iv.t_off_eff_us = iv.t_off_us + (float(self.plant["lag_close_s"]) + e2) * 1e6
        self.intervals = ivs    # with the valve's lag and jitter: what spoton.sprayanim draws

        target = self.target_mask()
        blanket_l = self.blanket_liters()
        banks: dict[str, Any] = {}
        self.masks: dict[str, np.ndarray] = {}
        for bank, mode in enumerate(self.cfg["boom"]["banks"]):
            banks[mode] = self.evaluate_bank(bank, [i for i in ivs if i.bank == bank], target,
                                             blanket_l)
            self.masks[mode] = self.last_mask
        return {
            "run_id": self.run.get("run_id"),
            "profile": self.run.get("profile"),
            "field": self.run["field"],
            "seed": self.run.get("seed"),
            "tags": self.run.get("tags", {}),
            "scene": str((self.cfg.get("scene") or {}).get("name", "drone")),
            "truth_source": "LOCAL_POSITION_NED (estimate)" if self.truth_is_estimate
            else ("ODOMETRY (belt simulator)"
                  if (self.cfg.get("scene") or {}).get("truth") == "odometry"
                  else "HIL_STATE_QUATERNION"),
            "truth_frame": self.truth_frame(),
            "duration_s": round((self.traj.t1 - self.traj.t0) / 1e6, 2),
            "blanket_liters": round(blanket_l, 4),
            "banks": banks,
            "perception": self.perception_metrics(),
            "self": self.self_diagnostics(),
            "timing": timing,
            "plant_assumptions": self.plant,
        }


def evaluate_run(run_dir: Path, write: bool = True,
                 plant_override: dict[str, float] | None = None) -> dict[str, Any]:
    ev = Evaluator(run_dir, plant_override)
    metrics = ev.evaluate()
    metrics["target"] = ev.run.get("target")
    if write and not plant_override:
        (run_dir / "metrics.json").write_text(json.dumps(metrics, indent=2), encoding="utf-8")
    return metrics


def summary_line(metrics: dict[str, Any]) -> str:
    parts = []
    for mode, b in metrics["banks"].items():
        on = b["edge_err_on_cm"]
        parts.append(f"{mode}: hit {b['hit_rate']} ({b['hits']}/{b['weeds']}), "
                     f"on-edge p95 {on['p95_abs']} cm, "
                     f"center p95 {b['center_err_cm']['p95_abs']} cm, "
                     f"{b['liters']} L")
    return " | ".join(parts)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("run_dir", type=Path)
    args = ap.parse_args()
    metrics = evaluate_run(args.run_dir)
    print(summary_line(metrics))
    print(f"wrote {args.run_dir / 'metrics.json'}")


if __name__ == "__main__":
    main()
