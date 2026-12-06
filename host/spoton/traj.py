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
        keep = np.concatenate(([True], np.diff(rows[:, 0]) > 0))[:len(rows)]
        self.rows = rows[keep]
        self.t = self.rows[:, 0]
        self.yaw_unwrapped = np.unwrap(self.rows[:, 7])

    @classmethod
    def from_csv(cls, path: Path) -> Traj:
        with open(path, encoding="utf-8") as f:
            has_rows = sum(1 for _ in f) > 1
        if not has_rows:
            return cls(np.zeros((0, len(POSE_COLUMNS))))
        return cls(np.loadtxt(path, delimiter=",", skiprows=1, ndmin=2))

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
    """Append-only CSV writer. Rows are buffered: the writer calls `flush` at the points
    where a killed process has to have its data on file."""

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


class ClockMap:
    """Offline map between two clocks from (local receive time, source time) pairs.

    Transport delay is never negative, so the lower envelope of  local - source  is the
    clock offset. The envelope is taken as the per-block minimum after removing a linear
    trend (the clocks may run at slightly different rates) and interpolated in between.
    """

    def __init__(self, t_local: np.ndarray, t_src: np.ndarray, block: float) -> None:
        t_local = np.asarray(t_local, dtype=np.float64)
        off = t_local - np.asarray(t_src, dtype=np.float64)
        order = np.argsort(t_local)
        t_local, off = t_local[order], off[order]
        self.n = len(t_local)
        if self.n == 0:
            self.t = np.zeros(1)
            self.o = np.zeros(1)
            self.slope = 0.0
            return
        self.t0 = float(t_local[0])
        x = t_local - self.t0
        blocks = (x // block).astype(np.int64)
        slope = 0.0
        for _ in range(3):  # refine the trend on the block minima
            det = off - slope * x
            idx = [int(np.flatnonzero(blocks == b)[np.argmin(det[blocks == b])])
                   for b in np.unique(blocks)]
            if len(idx) >= 2:
                slope = float(np.polyfit(x[idx], off[idx], 1)[0])
        self.slope = slope
        self.t = x[idx]
        self.o = off[idx] - slope * x[idx]

    def offset(self, t_local: np.ndarray | float) -> np.ndarray:
        """local - source at the given local times."""
        x = np.asarray(t_local, dtype=np.float64) - (self.t0 if self.n else 0.0)
        return np.interp(x, self.t, self.o) + self.slope * x

    def to_src(self, t_local: np.ndarray | float) -> np.ndarray:
        return np.asarray(t_local, dtype=np.float64) - self.offset(t_local)
