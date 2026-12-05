"""Load config/spoton.yaml, the single source of parameters for host and guest."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CONFIG = REPO_ROOT / "config" / "spoton.yaml"


def load_config(path: str | os.PathLike[str] | None = None) -> dict[str, Any]:
    """Read the YAML config. SPOTON_CONFIG overrides the default path.

    SPOTON_GUEST_IP and SPOTON_HOST_IP override the network addresses, so the same
    file works with bridged and user-mode guest networking.
    """
    cfg_path = Path(path or os.environ.get("SPOTON_CONFIG") or DEFAULT_CONFIG)
    with open(cfg_path, encoding="utf-8") as f:
        cfg: dict[str, Any] = yaml.safe_load(f)
    for env, key in (("SPOTON_GUEST_IP", "guest_ip"), ("SPOTON_HOST_IP", "host_ip")):
        if os.environ.get(env):
            cfg["network"][key] = os.environ[env]
    return cfg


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
