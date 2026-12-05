#!/usr/bin/env python3
"""Draw the architecture figure of the README (docs/media/architecture.png).

Usage: scripts/draw_architecture.py [--out FILE]
"""

from __future__ import annotations

import argparse
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.patches import FancyArrowPatch, FancyBboxPatch  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]

INK = "#1c2430"
MUTED = "#5b6573"
HOST_FILL, HOST_EDGE = "#f3f5f8", "#b9c1cc"
QNX_FILL, QNX_EDGE = "#eef7f3", "#1b7f5c"
BOX_FILL = "#ffffff"
ACCENT = "#1b7f5c"
LINK = "#c9892b"


def panel(ax: plt.Axes, x: float, y: float, w: float, h: float, title: str, fill: str,
          edge: str) -> None:
    ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0,rounding_size=1.2",
                                facecolor=fill, edgecolor=edge, linewidth=1.6))
    ax.text(x + 1.2, y + h - 1.6, title, fontsize=13, fontweight="bold", color=INK, va="top")


def box(ax: plt.Axes, x: float, y: float, w: float, h: float, title: str, lines: list[str],
        edge: str = HOST_EDGE) -> None:
    ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0,rounding_size=0.7",
                                facecolor=BOX_FILL, edgecolor=edge, linewidth=1.3))
    ax.text(x + 0.9, y + h - 1.0, title, fontsize=11, fontweight="bold", color=INK, va="top",
            family="monospace")
    for i, line in enumerate(lines):
        ax.text(x + 0.9, y + h - 3.1 - 1.75 * i, line, fontsize=9, color=MUTED, va="top")


def arrow(ax: plt.Axes, p0: tuple[float, float], p1: tuple[float, float], label: str,
          color: str, label_at: tuple[float, float], ha: str = "center", rad: float = 0.0) -> None:
    ax.add_patch(FancyArrowPatch(p0, p1, arrowstyle="-|>", mutation_scale=14, linewidth=1.8,
                                 color=color, connectionstyle=f"arc3,rad={rad}",
                                 shrinkA=0, shrinkB=0))
    ax.text(*label_at, label, fontsize=8.5, color=color, ha=ha, va="center",
            bbox={"facecolor": "white", "edgecolor": "none", "pad": 1.5, "alpha": 0.9})


def draw(out: Path) -> None:
    fig, ax = plt.subplots(figsize=(15.0, 7.4), dpi=140)
    ax.set_xlim(0, 150)
    ax.set_ylim(0, 74)
    ax.axis("off")

    panel(ax, 1, 1, 49, 72, "Host PC (Linux)", HOST_FILL, HOST_EDGE)
    panel(ax, 74, 1, 75, 72, "QNX 8.0 guest (QEMU/KVM, x86_64)", QNX_FILL, QNX_EDGE)
    ax.text(75.2, 67.6, "SLM starts the three processes in order and restarts the one that dies",
            fontsize=9, color=ACCENT, style="italic", va="top")

    # host
    box(ax, 3, 51.2, 20, 9.6, "PX4 SIH", ["simulated quadrotor:", "estimate and", "true state"])
    box(ax, 27, 51.2, 21, 9.6, "mav_relay.py",
        ["copies MAVLink to", "the guest and to", "the host tools"])
    box(ax, 3, 31.2, 45, 9.6, "camera.py, detector, perception.py",
        ["top-down view of the generated field at the vehicle's",
         "pose, weed detection, positions in field coordinates,",
         "heartbeat with the number of frames done"])
    box(ax, 3, 6.8, 45, 11.4, "recorder.py, evaluator.py, viz.py",
        ["records the valve edges and the true trajectory,",
         "applies the valve and drift model, lays the spray",
         "strips over the true weed positions: hits, errors,",
         "litres; Rerun view of the flight"])

    # guest: bridge with its three threads, the scheduler, the valve driver
    ax.add_patch(FancyBboxPatch((77, 4), 30, 61, boxstyle="round,pad=0,rounding_size=0.9",
                                facecolor="#ffffff", edgecolor=QNX_EDGE, linewidth=1.3))
    ax.text(78, 64, "bridge  (uid 803)", fontsize=11, fontweight="bold", color=INK, va="top",
            family="monospace")
    box(ax, 79, 52, 26, 8, "tel_rx   FIFO 50", ["MAVLink: position,", "velocity, clock offset"],
        HOST_EDGE)
    box(ax, 79, 32, 26, 8, "det_rx   sporadic 30",
        ["detections, commands;", "budget 2 ms per 20 ms"], HOST_EDGE)
    box(ax, 79, 8.5, 26, 8, "out_tx   FIFO 20", ["valve edges and status", "to the host"],
        HOST_EDGE)
    box(ax, 116, 43.6, 31, 16.4, "spraysched  (uid 802)",
        ["rx    message channel, inherits",
         "      the sender's priority",
         "exec  FIFO 60, 1 ms pulse timer:",
         "      telemetry, plan, valve commands",
         "      for three banks (full, distance, time)",
         "failsafes: telemetry lost, detector lost,",
         "      valve driver gone"], QNX_EDGE)
    box(ax, 116, 4.3, 31, 16.4, "boom  (uid 801)",
        ["resource manager /dev/boom",
         "ctl     devctl: set, keep-alive, all off",
         "0..7    one file per nozzle",
         "events  blocking stream of valve edges",
         "valve registers in shared memory;",
         "closes all valves if the scheduler",
         "is silent for 50 ms, or gone"], QNX_EDGE)

    # host internal
    arrow(ax, (23, 56), (27, 56), "", INK, (25, 58))
    arrow(ax, (37.5, 51.2), (37.5, 40.8), "pose", INK, (41.0, 46))
    # host <-> guest: one horizontal link per bridge thread
    arrow(ax, (48, 56), (79, 56), "MAVLink\nUDP 14550", LINK, (63, 58.6))
    arrow(ax, (48, 36), (79, 36), "detections (SPOT)\nUDP 15100", LINK, (63, 38.6))
    arrow(ax, (79, 12.5), (48, 12.5), "valve edges, status (SPOT)\nUDP 15000", LINK, (63, 15.1))
    # guest internal
    arrow(ax, (105, 56), (116, 56), "MsgSend", ACCENT, (110.5, 57.8))
    arrow(ax, (105, 38), (116, 47), "MsgSend", ACCENT, (109.3, 44.6))
    arrow(ax, (131.5, 43.6), (131.5, 20.7), "devctl", ACCENT, (135.6, 32))
    arrow(ax, (116, 12.5), (105, 12.5), "read\nevents", ACCENT, (110.5, 15.6))

    fig.subplots_adjust(left=0.005, right=0.995, top=0.995, bottom=0.005)
    out.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out)
    plt.close(fig)
    print(f"wrote {out}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", default=str(ROOT / "docs" / "media" / "architecture.png"))
    draw(Path(ap.parse_args().out))


if __name__ == "__main__":
    main()
