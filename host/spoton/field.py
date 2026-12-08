"""Synthetic field generator: an orthophoto plus ground truth for weeds and crops.

The same seed always gives the same field. Output goes to data/fields/<name>/:
  ortho.png   top-down image, px_m metres per pixel (git-ignored, regenerate it)
  truth.json  weeds and crops (id, n, e, r, kind), bounds, px_m, image origin
  meta.yaml   generation parameters

Image convention: row = (n - origin_n) / px_m, column = (e - origin_e) / px_m,
so north grows with the row index and east with the column index.

Usage: python -m spoton.field --name demo01 --seed 1
"""

from __future__ import annotations

import argparse
import json
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import cv2
import numpy as np
import yaml

from .config import REPO_ROOT, lane_centers_e_m, load_config, scene_name

# Colours are OpenCV HSV (H 0..179). The detector thresholds in the config are
# tuned to WEED_EASY; WEED_HARD overlaps the crop hue on purpose.
SOIL_BGR = (62, 84, 112)
CROP_HSV = (64, 210, 95)
WEED_EASY_HSV = (38, 190, 205)
WEED_HARD_HSV = (58, 200, 120)


@dataclass
class Field:
    ortho: np.ndarray  # BGR, uint8
    truth: dict[str, Any]

    @property
    def px_m(self) -> float:
        return float(self.truth["px_m"])

    @property
    def origin(self) -> tuple[float, float]:
        o = self.truth["origin"]
        return float(o["n_m"]), float(o["e_m"])

    def to_px(self, n_m: float, e_m: float) -> tuple[float, float]:
        """World (n, e) to image (column x, row y)."""
        on, oe = self.origin
        return (e_m - oe) / self.px_m, (n_m - on) / self.px_m


def field_dir(name: str) -> Path:
    return REPO_ROOT / "data" / "fields" / name


def _hsv_to_bgr(hsv: tuple[int, int, int]) -> tuple[int, int, int]:
    px = cv2.cvtColor(np.uint8([[hsv]]), cv2.COLOR_HSV2BGR)[0, 0]
    return int(px[0]), int(px[1]), int(px[2])


def _jitter(rng: np.random.Generator, hsv: tuple[int, int, int], dh: int, ds: int,
            dv: int) -> tuple[int, int, int]:
    h = int(np.clip(hsv[0] + rng.integers(-dh, dh + 1), 0, 179))
    s = int(np.clip(hsv[1] + rng.integers(-ds, ds + 1), 0, 255))
    v = int(np.clip(hsv[2] + rng.integers(-dv, dv + 1), 0, 255))
    return _hsv_to_bgr((h, s, v))


def _soil(rng: np.random.Generator, h: int, w: int) -> np.ndarray:
    """Procedural soil: base colour, low-frequency patches and fine grain."""
    img = np.empty((h, w, 3), np.uint8)
    lo = rng.normal(0.0, 1.0, (h // 64 + 2, w // 64 + 2)).astype(np.float32)
    chunk = 2048
    for r0 in range(0, h, chunk):
        r1 = min(h, r0 + chunk)
        # resize the matching slice of the low-frequency map
        s0, s1 = r0 // 64, r1 // 64 + 2
        patch = cv2.resize(lo[s0:s1], (w, (s1 - s0) * 64), interpolation=cv2.INTER_CUBIC)
        patch = patch[r0 - s0 * 64: r0 - s0 * 64 + (r1 - r0)]
        grain = rng.integers(-9, 10, (r1 - r0, w), dtype=np.int16)
        delta = (patch * 10.0).astype(np.int16) + grain
        for c in range(3):
            img[r0:r1, :, c] = np.clip(SOIL_BGR[c] + delta, 0, 255).astype(np.uint8)
    return img


def _draw_crop(img: np.ndarray, rng: np.random.Generator, x: float, y: float,
               r_px: float) -> None:
    """Narrow dark-green leaves radiating from the centre."""
    leaves = int(rng.integers(4, 7))
    a0 = rng.uniform(0, 180)
    for i in range(leaves):
        ang = a0 + i * 180.0 / leaves
        color = _jitter(rng, CROP_HSV, 2, 20, 15)
        cv2.ellipse(img, (int(round(x)), int(round(y))),
                    (max(1, int(r_px)), max(1, int(r_px * 0.16))), ang, 0, 360, color, -1,
                    cv2.LINE_AA)


def _draw_weed(img: np.ndarray, rng: np.random.Generator, x: float, y: float, r_px: float,
               base_hsv: tuple[int, int, int]) -> None:
    """Broad leaves that fill the weed's disc."""
    c = (int(round(x)), int(round(y)))
    cv2.circle(img, c, max(1, int(round(r_px * 0.93))), _jitter(rng, base_hsv, 1, 10, 10), -1,
               cv2.LINE_AA)
    lobes = int(rng.integers(5, 8))
    a0 = rng.uniform(0, 2 * math.pi)
    for i in range(lobes):
        ang = a0 + i * 2 * math.pi / lobes
        lx = x + math.cos(ang) * r_px * 0.55
        ly = y + math.sin(ang) * r_px * 0.55
        cv2.circle(img, (int(round(lx)), int(round(ly))), max(1, int(round(r_px * 0.45))),
                   _jitter(rng, base_hsv, 1, 12, 14), -1, cv2.LINE_AA)


def _place_weeds(rng: np.random.Generator, fc: dict[str, Any]) -> list[dict[str, Any]]:
    n0, n1 = (float(v) for v in fc["n_range_m"])
    e0, e1 = (float(v) for v in fc["e_range_m"])
    area100 = (n1 - n0) * (e1 - e0) / 100.0
    count = int(rng.poisson(float(fc["weed_density_per_100m2"]) * area100))
    n_centers = max(1, int(round(float(fc["weed_cluster"]["centers_per_100m2"]) * area100)))
    sigma = float(fc["weed_cluster"]["sigma_m"])
    centers = np.column_stack([rng.uniform(n0, n1, n_centers), rng.uniform(e0, e1, n_centers)])
    r0, r1 = (float(v) for v in fc["weed_radius_m"])

    weeds: list[dict[str, Any]] = []
    attempts = 0
    while len(weeds) < count and attempts < count * 200:
        attempts += 1
        if rng.random() < 0.7:
            cn, ce = centers[rng.integers(n_centers)]
            n, e = rng.normal(cn, sigma), rng.normal(ce, sigma)
        else:
            n, e = rng.uniform(n0, n1), rng.uniform(e0, e1)
        r = float(rng.uniform(r0, r1))
        if not (n0 + r <= n <= n1 - r and e0 + r <= e <= e1 - r):
            continue
        # keep weeds apart so each one is a separate blob for the detector
        if any(math.hypot(n - w["n"], e - w["e"]) < r + w["r"] + 0.06 for w in weeds):
            continue
        weeds.append({"id": len(weeds) + 1, "n": round(float(n), 4), "e": round(float(e), 4),
                      "r": round(r, 4), "kind": "weed"})
    return weeds


def _place_crops(rng: np.random.Generator, fc: dict[str, Any],
                 weeds: list[dict[str, Any]]) -> list[dict[str, Any]]:
    n0, n1 = (float(v) for v in fc["n_range_m"])
    e0, e1 = (float(v) for v in fc["e_range_m"])
    row_gap = float(fc["crop_row_spacing_m"])
    in_row = float(fc["crop_spacing_in_row_m"])
    r0, r1 = (float(v) for v in fc["crop_radius_m"])
    crops: list[dict[str, Any]] = []
    # as many rows as fit with their plants inside the field, centred on it
    rows = int((e1 - e0 - 2.0 * r1) / row_gap + 1e-9) + 1
    first = (e0 + e1) / 2.0 - (rows - 1) / 2.0 * row_gap
    for k in range(rows):
        e = first + k * row_gap
        n = n0 + in_row / 2.0
        while n < n1:
            cn = n + rng.normal(0.0, 0.015)
            ce = e + rng.normal(0.0, 0.015)
            r = float(rng.uniform(r0, r1))
            # a weed grows where there is no crop plant
            if not any(math.hypot(cn - w["n"], ce - w["e"]) < r + w["r"] + 0.02 for w in weeds):
                crops.append({"id": len(crops) + 1, "n": round(float(cn), 4),
                              "e": round(float(ce), 4), "r": round(r, 4), "kind": "crop"})
            n += in_row
    return crops


def generate(cfg: dict[str, Any], name: str, seed: int) -> Path:
    """Generate a field (a belt in the sorter scene) and write it to data/fields/<name>/.
    Returns that directory."""
    if scene_name(cfg) == "sorter":
        from .belt_field import generate as generate_belt
        return generate_belt(cfg, name, seed)
    fc = cfg["field"]
    rng = np.random.default_rng(seed)
    px_m = float(fc["px_m"])
    border = float(fc["border_m"])
    n0, n1 = (float(v) for v in fc["n_range_m"])
    e0, e1 = (float(v) for v in fc["e_range_m"])
    origin_n, origin_e = n0 - border, e0 - border
    h = int(round((n1 - n0 + 2 * border) / px_m))
    w = int(round((e1 - e0 + 2 * border) / px_m))

    weeds = _place_weeds(rng, fc)
    crops = _place_crops(rng, fc, weeds)

    img = _soil(rng, h, w)
    weed_hsv = WEED_EASY_HSV if fc.get("weed_style", "easy") == "easy" else WEED_HARD_HSV
    for c in crops:
        _draw_crop(img, rng, (c["e"] - origin_e) / px_m, (c["n"] - origin_n) / px_m, c["r"] / px_m)
    for wd in weeds:
        _draw_weed(img, rng, (wd["e"] - origin_e) / px_m, (wd["n"] - origin_n) / px_m,
                   wd["r"] / px_m, weed_hsv)

    out = field_dir(name)
    out.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(out / "ortho.png"), img, [cv2.IMWRITE_PNG_COMPRESSION, 3])
    truth = {
        "name": name,
        "seed": seed,
        "px_m": px_m,
        "origin": {"n_m": origin_n, "e_m": origin_e},
        "size_px": [w, h],
        "bounds": {"n_range_m": [n0, n1], "e_range_m": [e0, e1]},
        "lanes_e_m": lane_centers_e_m(cfg),
        "weed_style": fc.get("weed_style", "easy"),
        "weeds": weeds,
        "crops": crops,
    }
    (out / "truth.json").write_text(json.dumps(truth), encoding="utf-8")
    meta = {"name": name, "seed": seed, "field": fc, "weeds": len(weeds), "crops": len(crops)}
    (out / "meta.yaml").write_text(yaml.safe_dump(meta, sort_keys=False), encoding="utf-8")
    return out


def load_truth(name: str) -> dict[str, Any]:
    return json.loads((field_dir(name) / "truth.json").read_text(encoding="utf-8"))


def load_field(name: str) -> Field:
    d = field_dir(name)
    ortho = cv2.imread(str(d / "ortho.png"), cv2.IMREAD_COLOR)
    if ortho is None:
        raise FileNotFoundError(
            f"{d / 'ortho.png'} not found: run `python -m spoton.field --name {name}` first")
    return Field(ortho, load_truth(name))


def ensure_field(cfg: dict[str, Any], name: str, seed: int) -> Path:
    """Generate the field unless it already exists with the same seed and parameters."""
    d = field_dir(name)
    meta_path = d / "meta.yaml"
    if (d / "ortho.png").exists() and meta_path.exists():
        meta = yaml.safe_load(meta_path.read_text(encoding="utf-8"))
        if meta.get("seed") == seed and meta.get("field") == cfg["field"]:
            return d
    return generate(cfg, name, seed)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--name", default=None, help="field name (default: run.field)")
    ap.add_argument("--seed", type=int, default=None, help="random seed (default: run.seed)")
    ap.add_argument("--config", default=None)
    args = ap.parse_args()
    cfg = load_config(args.config)
    name = args.name or cfg["run"]["field"]
    seed = args.seed if args.seed is not None else int(cfg["run"]["seed"])
    out = generate(cfg, name, seed)
    truth = load_truth(name)
    print(f"field {name} seed {seed}: {len(truth['weeds'])} weeds, {len(truth['crops'])} crops, "
          f"{truth['size_px'][0]}x{truth['size_px'][1]} px -> {out}")


if __name__ == "__main__":
    main()
