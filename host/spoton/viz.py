"""Rerun logging for the live view (recorder and perception share one recording).

Map convention: the field is drawn with north to the right and east down, in
"map pixels" of MAP_RES_M metres (or the resolution log_map is given: a belt is
drawn finer), so a north-south lane is a horizontal line.

All functions are no-ops until init() has been called, so the rest of the code can
call them unconditionally.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import cv2
import numpy as np
import rerun as rr
import rerun.blueprint as rrb

MAP_RES_M = 0.02
TIMELINE = "px4_time"

# Fixed colours per mode (docs/SPEC.md section 4.11).
MODE_COLORS = {"full": (40, 200, 70), "distance": (255, 150, 30), "time": (235, 60, 60)}

_enabled = False
_origin = (0.0, 0.0)
_res = MAP_RES_M


def init(app_id: str, spawn: bool = False, recording_id: str | None = None,
         connect: str | None = None, save: Path | None = None, serve: bool = False) -> None:
    """Start logging. connect: gRPC URL of a running viewer ("" = default local one)."""
    global _enabled
    rr.init(app_id, recording_id=recording_id, spawn=spawn)
    sinks: list[Any] = []
    if connect is not None:
        sinks.append(rr.GrpcSink(connect) if connect else rr.GrpcSink())
    if save is not None:
        sinks.append(rr.FileSink(str(save)))
    if sinks:
        rr.set_sinks(*sinks)
    elif serve:
        uri = rr.serve_grpc()
        rr.serve_web_viewer(connect_to=uri, open_browser=False)
        print(f"rerun: web viewer on http://localhost:9090 (data {uri})", flush=True)
    _enabled = True


def enabled() -> bool:
    return _enabled


def set_time(t_us: float) -> None:
    rr.set_time(TIMELINE, duration=float(t_us) / 1e6)


def to_map(n: Any, e: Any) -> np.ndarray:
    """World (n, e) arrays to map pixel coordinates (x right = north, y down = east)."""
    return np.stack([(np.asarray(n, float) - _origin[0]) / _res,
                     (np.asarray(e, float) - _origin[1]) / _res], axis=-1)


def blueprint() -> rrb.Blueprint:
    return rrb.Blueprint(
        rrb.Vertical(
            rrb.Spatial2DView(origin="map", name="Field (north to the right)"),
            rrb.Horizontal(
                rrb.Spatial2DView(origin="camera", name="Camera + detections"),
                rrb.TextDocumentView(origin="status", name="SpotOn status"),
                rrb.TimeSeriesView(origin="plots", name="Speed (m/s)"),
                column_shares=[1, 1, 2],
            ),
            row_shares=[3, 2],
        ),
        collapse_panels=True,
    )


def log_map(ortho_bgr: np.ndarray, truth: dict[str, Any], res_m: float = MAP_RES_M) -> None:
    """Static background: the orthophoto, the field outline and the weeds (the defects
    on a belt), at res_m metres per map pixel."""
    global _origin, _res
    if not _enabled:
        return
    _origin = (float(truth["origin"]["n_m"]), float(truth["origin"]["e_m"]))
    _res = float(res_m)
    scale = float(truth["px_m"]) / _res
    small = cv2.resize(ortho_bgr, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    rgb = cv2.cvtColor(small, cv2.COLOR_BGR2RGB).transpose(1, 0, 2)  # rows = east, cols = north
    rr.send_blueprint(blueprint())
    rr.log("map/ortho", rr.Image(np.ascontiguousarray(rgb)).compress(jpeg_quality=80),
           static=True)
    n0, n1 = truth["bounds"]["n_range_m"]
    e0, e1 = truth["bounds"]["e_range_m"]
    outline = to_map([n0, n1, n1, n0, n0], [e0, e0, e1, e1, e0])
    rr.log("map/field", rr.LineStrips2D([outline], colors=[(255, 255, 255)], radii=[1.0]),
           static=True)
    weeds = truth["weeds"]
    if weeds:
        rr.log("map/weeds", rr.Points2D(
            to_map([w["n"] for w in weeds], [w["e"] for w in weeds]),
            radii=[w["r"] / _res for w in weeds], colors=[(255, 255, 0, 110)]), static=True)


def log_vehicle(t_us: float, track_n: Any, track_e: Any, footprint: list[tuple[float, float]],
                speed: float) -> None:
    if not _enabled:
        return
    set_time(t_us)
    if len(track_n) >= 2:
        rr.log("map/track", rr.LineStrips2D([to_map(track_n, track_e)], colors=[(90, 170, 255)],
                                            radii=[1.5]))
    if footprint:
        fn = [p[0] for p in footprint] + [footprint[0][0]]
        fe = [p[1] for p in footprint] + [footprint[0][1]]
        rr.log("map/camera_footprint", rr.LineStrips2D([to_map(fn, fe)],
                                                       colors=[(255, 255, 255)], radii=[1.0]))
    if len(track_n):
        rr.log("map/vehicle", rr.Points2D(to_map(track_n[-1:], track_e[-1:]), radii=[8.0],
                                          colors=[(90, 170, 255)]))
    rr.log("plots/speed", rr.Scalars([speed]))


def log_spray(t_us: float, mode: str, segments: list[tuple[float, float, float, float]],
              width_m: float) -> None:
    """Spray bands of one mode: segments are (n0, e0, n1, e1) centre lines."""
    if not _enabled:
        return
    set_time(t_us)
    strips = [to_map([s[0], s[2]], [s[1], s[3]]) for s in segments]
    rr.log(f"map/spray/{mode}", rr.LineStrips2D(
        strips, colors=[MODE_COLORS.get(mode, (200, 200, 200))],
        radii=[width_m / _res / 2.0]))


def log_status(t_us: float, markdown: str) -> None:
    if not _enabled:
        return
    set_time(t_us)
    rr.log("status", rr.TextDocument(markdown, media_type="text/markdown"))


def log_event(t_us: float, text: str) -> None:
    if not _enabled:
        return
    set_time(t_us)
    rr.log("events", rr.TextLog(text))


def log_camera(t_us: float, frame_bgr: np.ndarray, boxes: list[tuple[int, int, int, int]]) -> None:
    if not _enabled:
        return
    set_time(t_us)
    small = cv2.resize(frame_bgr, None, fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA)
    rr.log("camera/image", rr.Image(cv2.cvtColor(small, cv2.COLOR_BGR2RGB)).compress(
        jpeg_quality=75))
    arr = np.array(boxes, np.float32).reshape(-1, 4) * 0.5
    rr.log("camera/detections", rr.Boxes2D(array=arr, array_format=rr.Box2DFormat.XYWH,
                                           colors=[(255, 60, 60)]))
