"""Animate one stretch of a recorded flight: the vehicle passes and three trigger modes spray.

A top view with one panel per valve bank, north to the right. The boom and the camera's
view are drawn at the vehicle's true position. The blue strips are the evaluator's spray
strips, the ones the metrics are computed from (valve lag, jitter and droplet drift of
the plant model), and they grow as the spray lands. A weed's ring turns green or red
once the boom has passed it: hit or missed by that mode in the flight's metrics.

Neighbouring passes overlap by a few centimetres (field.e_range_m). What an earlier
pass sprayed along the edge of the picture is on the ground from the first frame. What
a later pass adds there is not drawn, though the metrics count it: for a picture that
shows everything a verdict rests on, take the lane that is flown last.

Usage: python -m spoton.sprayanim experiments/runs/<run> [--lane 0] [--from-m 56]
           [--length-m 12] [--fps 15] [--speed 0.5] [--out sprayanim.gif]
Without --lane and --from-m the stretch with the most weeds is chosen. --speed is the
playback speed against real time. The picture shows the width the boom covers in that
lane.
"""

from __future__ import annotations

import argparse
import copy
from pathlib import Path

import cv2
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402

from .evaluator import Evaluator  # noqa: E402
from .field import field_dir  # noqa: E402
from .spraymap import SPRAY_RGB, busiest_stretch  # noqa: E402

LABELS = {"full": "full (SpotOn)", "distance": "distance: fixed lead",
          "time": "time: timer set at detection"}
PASSED_M = 0.6      # a weed is judged once the boom is this far past it
WIDTH_PX, DPI = 864, 90


def pass_times(ev: Evaluator, lane_e: float, n0: float, n1: float) -> tuple[float, float, float]:
    """Start and end (PX4 us) of the pass over the stretch, and its direction (+1 north)."""
    t = np.arange(ev.traj.t0, ev.traj.t1, 20000.0)
    p = ev.traj.at(t)
    lead = float(ev.cfg["camera"]["ahead_m"]) + float(ev.cfg["camera"]["footprint_m"][0]) / 2.0
    on_lane = (np.abs(p["e"] - lane_e) < 0.6) & (np.hypot(p["vn"], p["ve"]) > 0.5)
    north = float(np.median(p["vn"][on_lane & (p["n"] > n0) & (p["n"] < n1)])) >= 0.0
    lo, hi = (n0 - lead - 0.5, n1 + 1.5) if north else (n0 - 1.5, n1 + lead + 0.5)
    sel = np.flatnonzero(on_lane & (p["n"] >= lo) & (p["n"] <= hi))
    if len(sel) < 2:
        raise RuntimeError("the vehicle never flies over this stretch")
    return float(t[sel[0]]), float(t[sel[-1]]), 1.0 if north else -1.0


def render(run_dir: Path, lane: int | None, from_m: float | None, length: float, fps: int,
           speed: float, out: Path) -> Path:
    ev = Evaluator(run_dir)
    metrics = ev.evaluate()
    truth = ev.truth_field
    weeds = truth["weeds"]
    lanes_e = [float(v) for v in truth["lanes_e_m"]]
    # exactly the width the boom covers: the next lane's spray stays out of the picture
    half = ev.band * len(ev.offsets) / 2.0
    b = truth["bounds"]
    n_range = (float(b["n_range_m"][0]), float(b["n_range_m"][1]))
    if lane is None and from_m is not None:      # the lane with the most weeds in the stretch
        lane, _ = busiest_stretch(weeds, lanes_e, half, (from_m, from_m + length), length)
    elif lane is not None and from_m is None:    # the busiest stretch of the lane
        _, from_m = busiest_stretch(weeds, [lanes_e[lane]], half, n_range, length)
    elif lane is None:
        lane, from_m = busiest_stretch(weeds, lanes_e, half, n_range, length)
    lane_e = lanes_e[lane]
    n0, n1, e0, e1 = from_m, from_m + length, lane_e - half, lane_e + half

    ortho = cv2.imread(str(field_dir(ev.run["field"]) / "ortho.png"))
    if ortho is None:
        raise RuntimeError("no ortho.png for this field (python -m spoton.field regenerates it)")
    px_m = float(truth["px_m"])
    r0, r1 = int(round((n0 - ev.origin_n) / px_m)), int(round((n1 - ev.origin_n) / px_m))
    c0, c1 = int(round((e0 - ev.origin_e) / px_m)), int(round((e1 - ev.origin_e) / px_m))
    base = cv2.cvtColor(ortho[r0:r1, c0:c1], cv2.COLOR_BGR2RGB)
    # one screen pixel per 2 cm is plenty for a picture this size
    base = cv2.resize(base, (base.shape[1] // 4, base.shape[0] // 4),
                      interpolation=cv2.INTER_AREA).astype(np.float32)
    scale = px_m / ev.grid
    g0 = (int(round(r0 * scale)), int(round(c0 * scale)))
    g1 = (int(round(r1 * scale)), int(round(c1 * scale)))
    thr = float(ev.plant["hit_threshold"])

    modes = list(ev.cfg["boom"]["banks"])
    shown = [w for w in weeds if n0 <= w["n"] <= n1 and e0 <= w["e"] <= e1]
    hit = {m: [ev.disc_coverage(ev.masks[m], w["n"], w["e"], w["r"]) >= thr for w in shown]
           for m in modes}
    # the intervals whose spray can reach the stretch, per bank
    near: dict[int, list] = {}
    for iv in ev.intervals:
        if iv.t_off_eff_us <= iv.t_on_eff_us:
            continue
        n, e, _, _ = ev.landing(np.array([iv.t_on_eff_us, iv.t_off_eff_us]), iv.nozzle)
        if max(n) >= n0 - 1.0 and min(n) <= n1 + 1.0 and abs(float(e[0]) - lane_e) <= half + 0.5:
            near.setdefault(iv.bank, []).append(iv)

    t_start, t_end, direction = pass_times(ev, lane_e, n0, n1)
    cam = ev.cfg["camera"]
    ahead, along, across = float(cam["ahead_m"]), *(float(v) for v in cam["footprint_m"])
    span = (ev.offsets[0] - ev.band / 2.0, ev.offsets[-1] + ev.band / 2.0)

    # A layout in pixels, the same in every frame: what does not change between two frames
    # costs nothing in the file. The panels have the proportions of the ground they show.
    left, right, top, title_h, gap, bottom = 22, 14, 34, 22, 6, 46
    panel_w = WIDTH_PX - left - right
    panel_h = int(round(2.0 * half * panel_w / length))
    height_px = top + len(modes) * (title_h + panel_h + gap) + bottom
    fig = plt.figure(figsize=(WIDTH_PX / DPI, height_px / DPI), dpi=DPI)
    axes = []
    for i in range(len(modes)):
        below = top + i * (title_h + panel_h + gap) + title_h + panel_h    # px from the top
        axes.append(fig.add_axes((left / WIDTH_PX, 1.0 - below / height_px,
                                  panel_w / WIDTH_PX, panel_h / height_px)))

    frames: list[Image.Image] = []
    for t in np.arange(t_start, t_end, 1e6 * speed / fps):
        p = ev.traj.at(np.array([t]))
        pn, pe, yaw = float(p["n"][0]), float(p["e"][0]), float(p["yaw"][0])
        v = float(np.hypot(p["vn"][0], p["ve"][0]))
        c, s = np.cos(yaw), np.sin(yaw)

        def world(fwd: float, right: float, pn=pn, pe=pe, c=c, s=s) -> tuple[float, float]:
            return pn + c * fwd - s * right, pe + s * fwd + c * right

        for ax, mode in zip(axes, modes, strict=True):
            bank = modes.index(mode)
            mask = np.zeros((ev.gh, ev.gw), np.uint8)
            for iv in near.get(bank, []):
                if iv.t_on_eff_us >= t:
                    continue
                part = copy.copy(iv)
                part.t_off_eff_us = min(iv.t_off_eff_us, t)
                ev.raster(mask, part)
            crop = cv2.resize(mask[g0[0]:g1[0], g0[1]:g1[1]], (base.shape[1], base.shape[0]),
                              interpolation=cv2.INTER_NEAREST).astype(bool)
            img = base.copy()
            img[crop] = 0.45 * img[crop] + 0.55 * SPRAY_RGB
            ax.clear()
            ax.imshow(np.clip(img, 0, 255).astype(np.uint8).transpose(1, 0, 2),
                      extent=(n0, n1, e1, e0), aspect="auto", interpolation="bilinear")
            done = 0
            for w, ok in zip(shown, hit[mode], strict=True):
                passed = (pn - w["n"]) * direction > PASSED_M
                done += int(passed and ok)
                color = "#ffffff" if not passed else "#39e75f" if ok else "#ff3b30"
                ax.add_patch(plt.Circle((w["n"], w["e"]), w["r"] + 0.03, fill=False,
                                        linewidth=1.0 if not passed else 1.8, edgecolor=color))
            # the camera's view (dashed) and the boom with its nozzles
            corners = [world(ahead + dx, dy) for dx, dy in
                       ((-along / 2, -across / 2), (along / 2, -across / 2),
                        (along / 2, across / 2), (-along / 2, across / 2))]
            ax.add_patch(plt.Polygon([(n, e) for n, e in corners], closed=True, fill=False,
                                     linestyle=(0, (4, 3)), linewidth=0.9, edgecolor="#ffffff",
                                     alpha=0.8))
            a, z = world(ev.x_boom, span[0]), world(ev.x_boom, span[1])
            ax.plot([a[0], z[0]], [a[1], z[1]], color="#111111", linewidth=3.2,
                    solid_capstyle="butt")
            for y in ev.offsets:
                n, e = world(ev.x_boom, y)
                ax.plot([n], [e], marker="o", markersize=4.2, color="#ffd60a",
                        markeredgecolor="#111111", markeredgewidth=0.6)
            ax.set_xlim(n0, n1)
            ax.set_ylim(e1, e0)
            ax.set_yticks([])
            ax.set_title(f"{LABELS.get(mode, mode)}: {done} of {len(shown)} weeds hit so far",
                         fontsize=10, loc="left", pad=3)
            if ax is not axes[-1]:
                ax.set_xticks([])
        axes[-1].set_xlabel("north (m)", fontsize=9)
        fig.suptitle(f"{metrics.get('profile')}: {v:4.1f} m/s    blue: spray on the ground "
                     "(plant model)    black bar: boom    dashed: camera view    "
                     "ring: green hit, red missed", fontsize=9, x=left / WIDTH_PX, ha="left",
                     y=1.0 - 8 / height_px, va="top")
        fig.canvas.draw()
        rgba = np.asarray(fig.canvas.buffer_rgba())
        frames.append(Image.fromarray(rgba[..., :3].copy()))
    plt.close(fig)

    out.parent.mkdir(parents=True, exist_ok=True)
    # One palette for all frames keeps the background from flickering. With optimize the
    # writer stores only the pixels that changed since the frame before, which is what
    # keeps the file small: the field does not move.
    palette = frames[len(frames) // 2].quantize(colors=160, method=Image.Quantize.MEDIANCUT)
    quantized = [f.quantize(palette=palette, dither=Image.Dither.NONE) for f in frames]
    step_ms = int(round(1000 / fps))
    durations = [step_ms] * (len(quantized) - 1) + [1500]    # rest on the last frame
    quantized[0].save(out, save_all=True, append_images=quantized[1:], duration=durations,
                      loop=0, optimize=True)
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("run_dir")
    ap.add_argument("--lane", type=int, default=None)
    ap.add_argument("--from-m", type=float, default=None, help="start of the stretch (north)")
    ap.add_argument("--length-m", type=float, default=12.0)
    ap.add_argument("--fps", type=int, default=15)
    ap.add_argument("--speed", type=float, default=0.5, help="playback speed against real time")
    ap.add_argument("--out", default=None, help="default: <run_dir>/sprayanim.gif")
    args = ap.parse_args()
    run_dir = Path(args.run_dir)
    out = Path(args.out) if args.out else run_dir / "sprayanim.gif"
    print(render(run_dir, args.lane, args.from_m, args.length_m, args.fps, args.speed, out))


if __name__ == "__main__":
    main()
