"""Flatten config/spoton.yaml into the key=value file read by the QNX programs.

The guest never parses YAML. Nested keys are joined with dots and lists with
commas, for example `planner.lag_open_s=0.06` and `boom.banks=full,distance,time`.

Usage: python -m spoton.guestconf [--guest-ip IP] > spoton.conf
"""

from __future__ import annotations

import argparse
from typing import Any

from .config import load_config


def flatten(node: Any, prefix: str = "") -> list[tuple[str, str]]:
    if isinstance(node, dict):
        out: list[tuple[str, str]] = []
        for key, value in node.items():
            out += flatten(value, f"{prefix}.{key}" if prefix else str(key))
        return out
    if isinstance(node, list | tuple):
        return [(prefix, ",".join(str(v) for v in node))]
    if isinstance(node, bool):
        return [(prefix, "1" if node else "0")]
    return [(prefix, str(node))]


def guest_conf(cfg: dict[str, Any]) -> str:
    # Only what the guest needs; the plant model in particular stays on the host.
    keep = ("network", "px4", "boom", "planner", "sched", "detector")
    lines = ["# Generated from config/spoton.yaml by host/spoton/guestconf.py - do not edit."]
    for section in keep:
        for key, value in flatten(cfg[section], section):
            lines.append(f"{key}={value}")
    cam = cfg["camera"]
    visible = float(cam["ahead_m"]) + float(cam["footprint_m"][0]) / 2.0
    lines.append(f"camera.visible_ahead_m={visible}")
    return "\n".join(lines) + "\n"


def parse_conf(text: str) -> dict[str, str]:
    """The key=value pairs of a spoton.conf (comments and blank lines skipped)."""
    out: dict[str, str] = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        out[key.strip()] = value.strip()
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--config", default=None)
    ap.add_argument("--guest-ip", default=None)
    ap.add_argument("--host-ip", default=None)
    args = ap.parse_args()
    cfg = load_config(args.config)
    if args.guest_ip:
        cfg["network"]["guest_ip"] = args.guest_ip
    if args.host_ip:
        cfg["network"]["host_ip"] = args.host_ip
    print(guest_conf(cfg), end="")


if __name__ == "__main__":
    main()
