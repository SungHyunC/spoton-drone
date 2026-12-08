"""Load the YAML configuration: the single source of parameters for host and guest.

config/spoton.yaml is the drone scene. A scene file can start from another one with
`extends: <file>` (a path relative to it): every top-level section the scene file
names replaces that section of the base whole, and the sections it leaves out come
from the base. config/sorter.yaml works this way.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CONFIG = REPO_ROOT / "config" / "spoton.yaml"


def config_path(path: str | os.PathLike[str] | None = None) -> Path:
    """The config file to use: `path`, else SPOTON_CONFIG, else config/spoton.yaml.
    A relative path that does not exist from the current directory is taken from the
    repository root."""
    p = Path(path or os.environ.get("SPOTON_CONFIG") or DEFAULT_CONFIG)
    if not p.is_absolute() and not p.exists():
        p = REPO_ROOT / p
    return p.resolve()


def _read(path: Path, seen: tuple[Path, ...] = ()) -> dict[str, Any]:
    if path in seen:
        raise ValueError(f"config files extend each other in a circle: {path}")
    with open(path, encoding="utf-8") as f:
        cfg: dict[str, Any] = yaml.safe_load(f) or {}
    base = cfg.pop("extends", None)
    if base:
        merged = _read((path.parent / str(base)).resolve(), (*seen, path))
        merged.update(cfg)  # a section named here replaces the base's section whole
        cfg = merged
    return cfg


def load_config(path: str | os.PathLike[str] | None = None) -> dict[str, Any]:
    """Read the YAML config (see config_path for which file).

    SPOTON_GUEST_IP and SPOTON_HOST_IP override the network addresses, so the same
    file works with bridged and user-mode guest networking.
    """
    cfg = _read(config_path(path))
    for env, key in (("SPOTON_GUEST_IP", "guest_ip"), ("SPOTON_HOST_IP", "host_ip")):
        if os.environ.get(env):
            cfg["network"][key] = os.environ[env]
    return cfg


def scene_name(cfg: dict[str, Any]) -> str:
    """"drone" (PX4 over a field) or "sorter" (the belt simulator under an ejector bar)."""
    return str((cfg.get("scene") or {}).get("name", "drone"))


def scene_label(cfg: dict[str, Any], key: str) -> str:
    """The name people read for a role in the scene: target (weed, defect), other
    (crop, good item), vehicle (drone, ejector bar)."""
    default = {"target": "weed", "other": "crop", "vehicle": "drone"}[key]
    return str(((cfg.get("scene") or {}).get("labels") or {}).get(key, default))


def field_name_for_seed(cfg: dict[str, Any], seed: int) -> str:
    """The field (or belt) a run with this seed uses: run.field for the configured seed,
    otherwise <run.field_prefix><seed>."""
    run = cfg["run"]
    if seed == int(run["seed"]):
        return str(run["field"])
    return f"{run.get('field_prefix', 'field_s')}{seed:02d}"


def nozzle_offsets_m(cfg: dict[str, Any]) -> list[float]:
    """Body-frame y offset of each nozzle (right positive), docs/SPEC.md section 6.2."""
    n = int(cfg["boom"]["n_nozzles"])
    spacing = float(cfg["boom"]["spacing_m"])
    return [(k - (n - 1) / 2.0) * spacing for k in range(n)]


def lane_centers_e_m(cfg: dict[str, Any]) -> list[float]:
    """East coordinate of each lane centre line."""
    e0, e1 = (float(v) for v in cfg["field"]["e_range_m"])
    lanes = int(cfg["mission"]["lanes"])
    width = (e1 - e0) / lanes
    return [e0 + (i + 0.5) * width for i in range(lanes)]
