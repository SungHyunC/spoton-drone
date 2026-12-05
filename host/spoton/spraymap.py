"""Draw where the spray landed in one run: a stretch of one lane per trigger mode.

The picture is the field image seen from above with the evaluator's spray strips laid
over it (the same strips the metrics are computed from, so valve lag, jitter and droplet
drift of the plant model are included). Weeds are ringed green when they were hit and
red when they were missed.

Usage: python -m spoton.spraymap experiments/runs/<run> [--lane 1] [--from-m 40]
           [--length-m 12] [--out spraymap.png]
Without --lane and --from-m the stretch with the most weeds is chosen.
"""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Any

import cv2
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402

from .evaluator import Evaluator  # noqa: E402
from .field import field_dir  # noqa: E402

SPRAY_RGB = np.array([40, 110, 255], dtype=np.float32)
MODE_TITLES = {"full": "full (SpotOn): landing point predicted from valve lag, drift and speed",
               "distance": "distance: fixed lead (right at 5 m/s), position as last reported",
               "time": "time: timer set at detection, from the speed at that moment"}


def busiest_stretch(weeds: list[dict[str, Any]], lanes_e: list[float], half_width: float,
                    n_range: tuple[float, float], length: float) -> tuple[int, float]:
    """Lane index and start (north, m) of the window of `length` with the most weeds."""
    best = (0, n_range[0], -1)
    for li, lane_e in enumerate(lanes_e):
        ns = sorted(w["n"] for w in weeds if abs(w["e"] - lane_e) <= half_width)
        start = n_range[0]
        while start + length <= n_range[1] + 1e-9:
            count = sum(1 for n in ns if start <= n <= start + length)
            if count > best[2]:
                best = (li, start, count)
            start += 1.0
    return best[0], best[1]


def draw(run_dir: Path, lane: int | None, from_m: float | None, length: float,
         out: Path) -> Path:
    ev = Evaluator(run_dir)
    metrics = ev.evaluate()
    truth = ev.truth_field
    weeds = truth["weeds"]
    lanes_e = [float(v) for v in truth["lanes_e_m"]]
    half = ev.band * len(ev.offsets) / 2.0 + 0.15
    b = truth["bounds"]
    n_range = (float(b["n_range_m"][0]), float(b["n_range_m"][1]))
    if lane is None or from_m is None:
        auto_lane, auto_from = busiest_stretch(weeds, lanes_e, half, n_range, length)
        lane = auto_lane if lane is None else lane
        from_m = auto_from if from_m is None else from_m
    lane_e = lanes_e[lane]
    n0, n1, e0, e1 = from_m, from_m + length, lane_e - half, lane_e + half

    ortho = cv2.imread(str(field_dir(ev.run["field"]) / "ortho.png"))
    if ortho is None:
        raise RuntimeError("no ortho.png for this field (python -m spoton.field regenerates it)")
    px_m = float(truth["px_m"])
    r0, r1 = int(round((n0 - ev.origin_n) / px_m)), int(round((n1 - ev.origin_n) / px_m))
    c0, c1 = int(round((e0 - ev.origin_e) / px_m)), int(round((e1 - ev.origin_e) / px_m))
    base = cv2.cvtColor(ortho[r0:r1, c0:c1], cv2.COLOR_BGR2RGB).astype(np.float32)
    scale = px_m / ev.grid                           # image pixels per grid cell, inverted
    g0 = (int(round(r0 * scale)), int(round(c0 * scale)))
    g1 = (int(round(r1 * scale)), int(round(c1 * scale)))
    thr = float(ev.plant["hit_threshold"])

    modes = list(ev.cfg["boom"]["banks"])
    fig, axes = plt.subplots(len(modes), 1, figsize=(12, 2.9 * len(modes)), dpi=110)
    for ax, mode in zip(np.atleast_1d(axes), modes, strict=True):
        mask = ev.masks[mode][g0[0]:g1[0], g0[1]:g1[1]]
        mask = cv2.resize(mask, (base.shape[1], base.shape[0]), interpolation=cv2.INTER_NEAREST)
        img = base.copy()
        sel = mask.astype(bool)
        img[sel] = 0.45 * img[sel] + 0.55 * SPRAY_RGB
        # north to the right, east downwards: a top view, not mirrored
        ax.imshow(np.clip(img, 0, 255).astype(np.uint8).transpose(1, 0, 2),
                  extent=(n0, n1, e1, e0), aspect="equal", interpolation="bilinear")
        hits = 0
        shown = [w for w in weeds if n0 <= w["n"] <= n1 and e0 <= w["e"] <= e1]
        for w in shown:
            hit = ev.disc_coverage(ev.masks[mode], w["n"], w["e"], w["r"]) >= thr
            hits += int(hit)
            ax.add_patch(plt.Circle((w["n"], w["e"]), w["r"] + 0.03, fill=False, linewidth=1.6,
                                    edgecolor="#39e75f" if hit else "#ff3b30"))
        bank = metrics["banks"][mode]
        ax.set_title(f"{MODE_TITLES.get(mode, mode)}\nthis stretch: {hits} of {len(shown)} weeds "
                     f"hit; whole flight: {bank['hits']} of {bank['weeds']}", fontsize=10,
                     loc="left")
        ax.set_ylabel("east (m)")
    np.atleast_1d(axes)[-1].set_xlabel(
        f"north (m)   run {run_dir.name}, profile {metrics.get('profile')}, lane {lane}   "
        "blue: where the spray landed (plant model)   green/red ring: weed hit/missed")
    fig.tight_layout()
    out.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out)
    plt.close(fig)
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("run_dir")
    ap.add_argument("--lane", type=int, default=None)
    ap.add_argument("--from-m", type=float, default=None, help="start of the stretch (north)")
    ap.add_argument("--length-m", type=float, default=12.0)
    ap.add_argument("--out", default=None, help="default: <run_dir>/spraymap.png")
    args = ap.parse_args()
    run_dir = Path(args.run_dir)
    out = Path(args.out) if args.out else run_dir / "spraymap.png"
    print(draw(run_dir, args.lane, args.from_m, args.length_m, out))


if __name__ == "__main__":
    main()
