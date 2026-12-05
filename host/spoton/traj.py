"""Trajectory tables (time -> pose) with interpolation, and CSV helpers for run folders."""

from __future__ import annotations

import csv
import math
from pathlib import Path

import numpy as np

EARTH_RADIUS_M = 6371000.0

POSE_COLUMNS = ("t_us", "n", "e", "d", "vn", "ve", "vd", "yaw")


class Traj:
    """Pose samples on the PX4 boot clock (microseconds), linearly interpolated."""

    def __init__(self, rows: np.ndarray) -> None:
        if rows.ndim != 2 or rows.shape[1] != len(POSE_COLUMNS):
            raise ValueError("trajectory needs columns " + ",".join(POSE_COLUMNS))
        order = np.argsort(rows[:, 0], kind="stable")
        rows = rows[order]
        keep = np.concatenate(([True], np.diff(rows[:, 0]) > 0))
        self.rows = rows[keep]
        self.t = self.rows[:, 0]
        self.yaw_unwrapped = np.unwrap(self.rows[:, 7])

    @classmethod
    def from_csv(cls, path: Path) -> Traj:
        data = np.loadtxt(path, delimiter=",", skiprows=1, ndmin=2)
        return cls(data)

    def __len__(self) -> int:
        return len(self.t)

    @property
    def t0(self) -> float:
        return float(self.t[0])

    @property
    def t1(self) -> float:
        return float(self.t[-1])

    def at(self, t_us: np.ndarray | float) -> dict[str, np.ndarray]:
        """Interpolated n, e, vn, ve, yaw at the given times (clamped to the ends)."""
        t = np.asarray(t_us, dtype=np.float64)
        r = self.rows
        return {
            "n": np.interp(t, self.t, r[:, 1]),
            "e": np.interp(t, self.t, r[:, 2]),
            "vn": np.interp(t, self.t, r[:, 4]),
            "ve": np.interp(t, self.t, r[:, 5]),
            "yaw": np.interp(t, self.t, self.yaw_unwrapped),
        }


def latlon_to_ne(lat_deg: float, lon_deg: float, lat0_deg: float,
                 lon0_deg: float) -> tuple[float, float]:
    """Flat-earth north/east offset (m) of a point from a reference, fine over ~100 m."""
    n = math.radians(lat_deg - lat0_deg) * EARTH_RADIUS_M
    e = math.radians(lon_deg - lon0_deg) * EARTH_RADIUS_M * math.cos(math.radians(lat0_deg))
    return n, e


def quat_to_yaw(w: float, x: float, y: float, z: float) -> float:
    return math.atan2(2.0 * (w * z + x * y), 1.0 - 2.0 * (y * y + z * z))


class CsvLog:
    """Append-only CSV writer that flushes every row, so a killed run keeps its data."""

    def __init__(self, path: Path, columns: tuple[str, ...] | list[str]) -> None:
        self._f = open(path, "w", newline="", encoding="utf-8")
        self._w = csv.writer(self._f)
        self._w.writerow(columns)
        self._f.flush()

    def row(self, values: tuple | list) -> None:
        self._w.writerow(values)

    def flush(self) -> None:
        self._f.flush()

    def close(self) -> None:
        self._f.close()


def read_csv_dicts(path: Path) -> list[dict[str, float]]:
    """Read a numeric CSV into a list of dicts (empty list if the file is missing)."""
    if not path.exists():
        return []
    with open(path, newline="", encoding="utf-8") as f:
        return [{k: float(v) for k, v in row.items()} for row in csv.DictReader(f)]
