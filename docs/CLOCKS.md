# Clocks

SpotOn turns positions into valve times, so it depends on clocks twice. The scheduler
has to know when the autopilot took the samples it plans with (*Two clocks*), and the
virtual test bed has to keep its clocks running the way real hardware would (*Test
bed clocks*). Both moved here from the README on 2026-12-09.

## Two clocks

The autopilot stamps its data with its own boot time; the scheduler plans on the
guest's `CLOCK_MONOTONIC`. At 7 m/s one millisecond between the two is 7 mm on the
ground, so the bridge keeps their offset (`qnx/common/clocksync.c`, unit test
`tests/test_clocksync.c`):

- Every stamped message gives one observation, receive time minus stamp. That is the
  offset plus the transport delay plus the age the stamp already had when the message
  left. Delay and age are never negative, so the offset is the floor under the
  observations.
- The observations are MAVLink `TIMESYNC` messages, which PX4 stamps at the moment it
  sends them; the bridge asks for 20 per second. The stamp of a position message is the
  time of the sample in it, and that sample can be old when the message leaves. In our
  recordings the simulated PX4 often sent a sample that was one 4 ms step old: between
  5 % and 91 % of the ground-truth messages of a flight, depending on the launch. An
  earlier version of the bridge used the stamps of the position messages and was 4 ms
  off for most of one flight.
- Two clocks drift apart at a steady rate, so the floor is a line. The estimator keeps
  the least-delayed observation of each second for 64 s, fits the drift rate to the
  ones that reached the floor, and reports the lowest of them carried forward at that
  rate. The long memory keeps the floor in place while the link is slow for a while.
- Without `TIMESYNC` for 2 s the bridge falls back to the stamps of the position
  samples and says so in its log.

## Test bed clocks

SpotOn maps the autopilot's time stamps onto the scheduler's clock and relies on both
clocks running evenly, as two crystal oscillators do. A virtual test bed has to be
built so that this holds. On our development PC (WSL2) two time services steered the
host's clock against each other, by up to 3 % for seconds at a time, and at first both
the simulated autopilot and the guest followed it, which made every early flight
useless. The test bed no longer uses that clock:

- the simulated autopilot is paced against the host's `CLOCK_MONOTONIC_RAW`, which
  no time service adjusts, and it makes up for a simulation step that ends late, so
  that its clock does not lose the time (`third_party/px4/sih_realtime_pacing.patch`);
- the guest is started with an invariant TSC (`-cpu host,+invtsc`), so that QEMU
  tells it the frequency of the counter its clock is built on; otherwise a guest
  has to measure that frequency at boot against an emulated timer, which follows
  the host's steered clock;
- the recorder stamps arrivals with `CLOCK_MONOTONIC_RAW` (`host/spoton/hostclock.py`).

Two checks guard this (limits in `config/spoton.yaml`, section `clockcheck`). Before
a flight, `python -m spoton.clockcheck` measures the rate of the guest's clock
against the host's raw clock, and a flight outside 200 ppm is not flown. After a
flight, the evaluator measures the rate of the autopilot's simulated clock and how
far it strayed from a straight line (a simulator that stalls shows there), and
whether PX4's `TIMESYNC` messages were arriving; runs outside 200 ppm or 2 ms, or
with fewer than 2 such messages per second, are listed in the summary. It looks at
the recording from 66 s before the first valve edge, which is as far back as the
bridge's clock alignment remembers, or from the first `TIMESYNC` if that came later,
to the last edge. These are properties of the virtual test bed, not of the guest
system.

The bridge aligns the two clocks with time stamps that travel one way, so it takes
the least-delayed arrival of the last 64 s as the clock offset
(`qnx/common/clocksync.c`). When the autopilot's clock falls behind in one step, the
bridge cannot tell that from a link that became slower, and it keeps the earlier
offset until those 64 s have passed. A crystal-driven clock does not do this. Our
simulated one did. In the first seconds after a start, PX4's simulation loop is
sometimes held for tens of milliseconds, and on the first start in a new build
directory for more than 50 ms; the pacing patch then began a new time line instead
of catching up. We found this when we followed the steps of the README in a fresh
clone, after the 54 flights. In that flight the simulated clock fell 57 ms behind,
the scheduler's clock offset stayed 57 ms off for 66 s, and `full` hit 29 of 69
weeds. The check of the recording then looked only at the 10 s before the first
edge and passed the flight. Since then the patch catches up, and the check covers
the bridge's memory. Evaluated again with this check, the recordings of the 54
flights all pass it (the simulated clock strayed 0.38 ms at most), and no other
number changed.

The evaluator does not take the scheduler's word for the time of a valve edge. It
maps the scheduler's clock to the recorder's and the recorder's to the autopilot's
from the arrival times of their datagrams (`host/spoton/evaluator.py`:
`retime_edges`), and reports how far the scheduler's own estimate was from that
(`timing.sched_clock_est_err_ms`).

## The sorter scene

The belt simulator takes PX4's place on the same ports (`host/spoton/beltsim.py`,
[`SORTER.md`](SORTER.md)). It samples the belt on whole milliseconds of the host's
`CLOCK_MONOTONIC_RAW` and stamps `TIMESYNC` as the message leaves, as the patched PX4
SIH does, so the bridge aligns its clock with the same code, and the same two checks
run before and after every run.
