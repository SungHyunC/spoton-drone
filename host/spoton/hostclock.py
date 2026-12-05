"""The host clock that the test bed measures with.

Linux time services steer CLOCK_MONOTONIC: they change its rate so that it follows a
reference. On the WSL2 development host two of them corrected it against each other,
by up to 2 % for seconds at a time. CLOCK_MONOTONIC_RAW counts the same oscillator
without those corrections. Every host timestamp that enters a result is taken from it,
and the patched PX4 lockstep loop takes its pace from it
(third_party/px4/sih_realtime_pacing.patch), so the test bed does not depend on how
the host's clock is disciplined.
"""

from __future__ import annotations

import time

RAW_ID: int | None = getattr(time, "CLOCK_MONOTONIC_RAW", None)


def steady_ns() -> int:
    """Nanoseconds on the host clock that no time service steers."""
    if RAW_ID is None:      # not Linux: the offline tools and the unit tests still work
        return time.monotonic_ns()
    return time.clock_gettime_ns(RAW_ID)
