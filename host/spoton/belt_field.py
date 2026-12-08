"""Synthetic conveyor belt for the sorter scene: a top-down image plus ground truth.

A belt is written like a field (field.py), so everything that reads a field reads a
belt: north runs along the belt, east across it, and truth.json lists the items the
ejector must remove under "weeds" and the good items under "crops". The names people
read come from scene.labels in the config (defect, good item).

Items are round, lie apart in a single layer, and differ by colour: good items are
orange, defects green. The same seed always gives the same belt.

Usage: python -m spoton.belt_field --name belt_s01 --seed 1 --config config/sorter.yaml
"""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
from typing import Any

import cv2
import numpy as np
import yaml

from .config import lane_centers_e_m, load_config
from .field import _hsv_to_bgr, field_dir, load_truth

BELT_BGR = (60, 58, 56)        # dark rubber
RAIL_BGR = (150, 146, 140)     # side guides beyond the belt's edges
GOOD_HSV = (12, 200, 215)      # orange
DEFECT_HSV = (62, 165, 150)    # green: what the colour detector looks for


def _belt(rng: np.random.Generator, h: int, w: int, rail_cols: tuple[int, int]) -> np.ndarray:
    """Rubber with a fine grain and faint lengthwise streaks; metal guides at the sides."""
    img = np.empty((h, w, 3), np.uint8)
    streaks = rng.normal(0.0, 2.0, w).astype(np.float32)
    chunk = 4096
    for r0 in range(0, h, chunk):
        r1 = min(h, r0 + chunk)
        grain = rng.integers(-5, 6, (r1 - r0, w), dtype=np.int16)
        delta = grain + streaks.astype(np.int16)[None, :]
        for c in range(3):
            img[r0:r1, :, c] = np.clip(BELT_BGR[c] + delta, 0, 255).astype(np.uint8)
    left, right = rail_cols
    img[:, :max(0, left)] = RAIL_BGR
    img[:, min(w, right):] = RAIL_BGR
    return img


def _draw_item(img: np.ndarray, rng: np.random.Generator, x: float, y: float, r_px: float,
               hsv: tuple[int, int, int]) -> None:
    """A round item: body, a slightly darker rim and a soft highlight, all in its hue
    (and all inside the detector's colour range for a defect, so it sees the whole disc)."""
    h, s, v = hsv
    jitter = (int(rng.integers(-2, 3)), int(rng.integers(-12, 13)), int(rng.integers(-12, 13)))
    body = (h + jitter[0], min(255, s + jitter[1]), min(255, v + jitter[2]))
    rim = (body[0], body[1], int(body[2] * 0.78))
    shine = (body[0], int(body[1] * 0.75), min(255, body[2] + 25))

    def disc(cx: float, cy: float, r: float, hsv_c: tuple[int, int, int]) -> None:
        # coordinates in 1/16 pixel (shift 4): the disc sits where the truth says, to the subpixel
        cv2.circle(img, (int(round(cx * 16)), int(round(cy * 16))), int(round(r * 16)),
                   _hsv_to_bgr(hsv_c), -1, cv2.LINE_AA, 4)

    disc(x, y, r_px, rim)
    disc(x, y, r_px - 2.0, body)
    disc(x - r_px * 0.35, y - r_px * 0.35, r_px * 0.28, shine)


def _place(rng: np.random.Generator, fc: dict[str, Any], count: int, radius: tuple[float, float],
           placed: list[dict[str, Any]], kind: str) -> list[dict[str, Any]]:
    """Uniformly at random on the belt, keeping min_gap_m from every item already there."""
    n0, n1 = (float(v) for v in fc["n_range_m"])
    e0, e1 = (float(v) for v in fc["e_range_m"])
    gap = float(fc["min_gap_m"])
    out: list[dict[str, Any]] = []
    attempts = 0
    while len(out) < count and attempts < count * 400:
        attempts += 1
        r = float(rng.uniform(*radius))
        n = float(rng.uniform(n0 + r, n1 - r))
        e = float(rng.uniform(e0 + r, e1 - r))
        if any(math.hypot(n - o["n"], e - o["e"]) < r + o["r"] + gap for o in (*placed, *out)):
            continue
        out.append({"id": len(out) + 1, "n": round(n, 4), "e": round(e, 4), "r": round(r, 4),
                    "kind": kind})
    return out


def generate(cfg: dict[str, Any], name: str, seed: int) -> Path:
    """Generate a belt and write it to data/fields/<name>/. Returns that directory."""
    fc = cfg["field"]
    rng = np.random.default_rng(seed)
    px_m = float(fc["px_m"])
    border = float(fc["border_m"])
    n0, n1 = (float(v) for v in fc["n_range_m"])
    e0, e1 = (float(v) for v in fc["e_range_m"])
    origin_n, origin_e = n0 - border, e0 - border
    h = int(round((n1 - n0 + 2 * border) / px_m))
    w = int(round((e1 - e0 + 2 * border) / px_m))
    area = (n1 - n0) * (e1 - e0)

    # defects first: their number is what the experiments are about
    defects = _place(rng, fc, int(rng.poisson(float(fc["defect_per_m2"]) * area)),
                     tuple(fc["defect_radius_m"]), [], "weed")
    good = _place(rng, fc, int(rng.poisson(float(fc["good_per_m2"]) * area)),
                  tuple(fc["good_radius_m"]), defects, "crop")

    rail = (int(round((e0 - 0.02 - origin_e) / px_m)), int(round((e1 + 0.02 - origin_e) / px_m)))
    img = _belt(rng, h, w, rail)
    for kind, items in ((GOOD_HSV, good), (DEFECT_HSV, defects)):
        for it in items:
            _draw_item(img, rng, (it["e"] - origin_e) / px_m, (it["n"] - origin_n) / px_m,
                       it["r"] / px_m, kind)

    out = field_dir(name)
    out.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(out / "ortho.png"), img, [cv2.IMWRITE_PNG_COMPRESSION, 3])
    truth = {
        "name": name,
        "seed": seed,
        "scene": "sorter",
        "px_m": px_m,
        "origin": {"n_m": origin_n, "e_m": origin_e},
        "size_px": [w, h],
        "bounds": {"n_range_m": [n0, n1], "e_range_m": [e0, e1]},
        "lanes_e_m": lane_centers_e_m(cfg),
        "labels": {"weeds": "defects", "crops": "good items"},
        "background_bgr": list(BELT_BGR),
        "weeds": defects,
        "crops": good,
    }
    (out / "truth.json").write_text(json.dumps(truth), encoding="utf-8")
    meta = {"name": name, "seed": seed, "scene": "sorter", "field": fc, "defects": len(defects),
            "good_items": len(good)}
    (out / "meta.yaml").write_text(yaml.safe_dump(meta, sort_keys=False), encoding="utf-8")
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--name", default=None, help="belt name (default: run.field)")
    ap.add_argument("--seed", type=int, default=None, help="random seed (default: run.seed)")
    ap.add_argument("--config", default="config/sorter.yaml")
    args = ap.parse_args()
    cfg = load_config(args.config)
    name = args.name or cfg["run"]["field"]
    seed = args.seed if args.seed is not None else int(cfg["run"]["seed"])
    out = generate(cfg, name, seed)
    truth = load_truth(name)
    print(f"belt {name} seed {seed}: {len(truth['weeds'])} defects, {len(truth['crops'])} good "
          f"items, {truth['size_px'][0]}x{truth['size_px'][1]} px -> {out}")


if __name__ == "__main__":
    main()
