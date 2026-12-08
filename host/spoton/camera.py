"""2.5D virtual camera: a rotated crop of the orthophoto ahead of the vehicle.

Simplification (stated in the README): there is no perspective. The camera sees a
ground rectangle of footprint_m (along x across) whose centre is ahead_m in front
of the vehicle and which turns with the yaw angle.

Image convention: the top row is the far edge (forward), columns grow to the
vehicle's right. Frames are rendered with the true pose; pixel_to_world() is
called with the estimated pose, as a real system would have to.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

import cv2
import numpy as np

from .field import SOIL_BGR, Field


@dataclass(frozen=True)
class Pose:
    n_m: float
    e_m: float
    yaw_rad: float


class Camera:
    def __init__(self, cfg: dict[str, Any], field: Field) -> None:
        cc = cfg["camera"]
        self.field = field
        self.width, self.height = (int(v) for v in cc["size_px"])
        self.along_m, self.across_m = (float(v) for v in cc["footprint_m"])
        self.ahead_m = float(cc["ahead_m"])
        self.motion_blur = bool(cc.get("motion_blur", False))
        self.exposure_s = float(cc.get("exposure_s", 0.002))
        self.m_per_px_along = self.along_m / self.height
        self.m_per_px_across = self.across_m / self.width
        # what the camera sees beyond the edges of the image (a belt has its own colour)
        self.background = tuple(int(c) for c in field.truth.get("background_bgr", SOIL_BGR))

    def pixel_to_world(self, x: float, y: float, pose: Pose) -> tuple[float, float]:
        """Image pixel to world (n, e) for a camera at the given pose."""
        fwd = self.ahead_m + (self.height / 2.0 - y) * self.m_per_px_along
        right = (x - self.width / 2.0) * self.m_per_px_across
        c, s = math.cos(pose.yaw_rad), math.sin(pose.yaw_rad)
        return pose.n_m + c * fwd - s * right, pose.e_m + s * fwd + c * right

    def footprint_corners(self, pose: Pose) -> list[tuple[float, float]]:
        """World (n, e) of the four image corners, in drawing order."""
        w, h = self.width, self.height
        return [self.pixel_to_world(x, y, pose) for x, y in ((0, 0), (w, 0), (w, h), (0, h))]

    def render(self, pose: Pose, speed_mps: float = 0.0) -> np.ndarray:
        """Render the frame seen from `pose` (use the true pose here)."""
        f = self.field
        px = f.px_m
        on, oe = f.origin
        a, b = self.m_per_px_along, self.m_per_px_across
        c, s = math.cos(pose.yaw_rad), math.sin(pose.yaw_rad)
        fwd0 = self.ahead_m + self.height / 2.0 * a
        right0 = -self.width / 2.0 * b
        # destination pixel (x, y) -> source pixel (column, row) in the orthophoto
        m = np.array([
            [c * b / px, -s * a / px, (pose.e_m - oe + s * fwd0 + c * right0) / px],
            [-s * b / px, -c * a / px, (pose.n_m - on + c * fwd0 - s * right0) / px],
        ], dtype=np.float64)
        img = cv2.warpAffine(f.ortho, m, (self.width, self.height),
                             flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP,
                             borderMode=cv2.BORDER_CONSTANT, borderValue=self.background)
        if self.motion_blur:
            k = int(round(speed_mps * self.exposure_s / a))
            if k >= 2:
                img = cv2.blur(img, (1, k))
        return img

    def first_seen_ahead_m(self) -> float:
        """Distance ahead of the vehicle at which a weed enters the image."""
        return self.ahead_m + self.along_m / 2.0
