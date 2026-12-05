"""HSV weed detector: threshold, clean up, and measure connected blobs."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

import cv2
import numpy as np


@dataclass(frozen=True)
class PixelDetection:
    x: float  # column of the blob centre
    y: float  # row of the blob centre
    radius_px: float  # radius of the circle with the blob's area
    conf: float
    box: tuple[int, int, int, int]  # x, y, w, h


class HsvDetector:
    """Finds weed-coloured blobs. Blobs cut by the image border are skipped: their
    centre and size would be wrong, and the weed is seen whole in a later frame."""

    def __init__(self, cfg: dict[str, Any]) -> None:
        hc = cfg["detector"]["hsv"]
        self.lower = np.array(hc["lower"], np.uint8)
        self.upper = np.array(hc["upper"], np.uint8)
        self.min_area_px = int(hc["min_area_px"])
        self.kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))

    def detect(self, bgr: np.ndarray) -> list[PixelDetection]:
        hsv = cv2.cvtColor(bgr, cv2.COLOR_BGR2HSV)
        mask = cv2.inRange(hsv, self.lower, self.upper)
        mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, self.kernel)
        mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, self.kernel)
        n, _labels, stats, centroids = cv2.connectedComponentsWithStats(mask, connectivity=8)
        h, w = mask.shape
        out: list[PixelDetection] = []
        for i in range(1, n):
            x, y, bw, bh, area = (int(v) for v in stats[i])
            if area < self.min_area_px:
                continue
            if x <= 0 or y <= 0 or x + bw >= w or y + bh >= h:
                continue
            # a weed is roughly a disc: a poor fill ratio means a doubtful blob
            radius = math.sqrt(area / math.pi)
            fill = area / (math.pi * (max(bw, bh) / 2.0) ** 2)
            conf = float(min(1.0, max(0.0, fill)))
            out.append(PixelDetection(float(centroids[i][0]), float(centroids[i][1]), radius,
                                      conf, (x, y, bw, bh)))
        return out
