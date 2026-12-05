#!/usr/bin/env python3
"""M0 gate check: arm, take off to 3 m, hover, land - against a running PX4 SIH.

Usage: scripts/px4_sih.sh start && python scripts/hover_test.py
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

from mavsdk import System

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "host"))

from spoton.config import load_config  # noqa: E402


async def main() -> int:
    cfg = load_config()
    alt = float(cfg["mission"]["alt_m"])
    drone = System()
    await drone.connect(system_address=cfg["network"]["mavsdk_url"])
    print("waiting for PX4 ...", flush=True)
    async for state in drone.core.connection_state():
        if state.is_connected:
            break
    info = await drone.info.get_version()
    print(f"connected: PX4 {info.flight_sw_major}.{info.flight_sw_minor}.{info.flight_sw_patch}")
    async for health in drone.telemetry.health():
        if health.is_global_position_ok and health.is_home_position_ok and health.is_armable:
            break
    print("health ok: global position, home position, armable")

    await drone.action.set_takeoff_altitude(alt)
    await drone.action.arm()
    print("armed")
    await drone.action.takeoff()
    peak = 0.0
    async for pv in drone.telemetry.position_velocity_ned():
        peak = max(peak, -pv.position.down_m)
        if -pv.position.down_m >= alt - 0.2:
            break
    print(f"reached {peak:.2f} m, hovering 5 s")
    samples = []
    async def collect() -> None:
        async for pv in drone.telemetry.position_velocity_ned():
            samples.append((pv.position.north_m, pv.position.east_m, -pv.position.down_m))
    task = asyncio.ensure_future(collect())
    await asyncio.sleep(5.0)
    task.cancel()
    if samples:
        n = [s[0] for s in samples]
        e = [s[1] for s in samples]
        h = [s[2] for s in samples]
        print(f"hover: {len(samples)} samples, north {min(n):.2f}..{max(n):.2f} m, "
              f"east {min(e):.2f}..{max(e):.2f} m, height {min(h):.2f}..{max(h):.2f} m")
    await drone.action.land()
    print("landing")
    async for armed in drone.telemetry.armed():
        if not armed:
            break
    print("landed and disarmed: HOVER TEST PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
