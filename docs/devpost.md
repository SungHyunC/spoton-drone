# Devpost submission draft

- Title: **SpotOn: QNX-timed spot spraying for drones**
- Category: Robotics & Medical
- Bonus: Best use of QNX-specific Technologies (see the README section "QNX evidence")
- Built with: qnx, qemu, px4, mavlink, c, python, opencv, rerun

Fields marked `<...>` are filled from `experiments/summary/summary.md` after the runs on
the QNX guest. Do not submit with a placeholder left in.

## Inspiration

Spot spraying puts herbicide on the weed and not on the crop or the soil. On a drone
the hard part is timing. At 7 m/s a valve that opens 10 ms late moves the spray by
7 cm, and the right moment changes whenever the drone changes speed. We wanted to see
how far careful scheduling on a real-time operating system can take this.

## What it does

SpotOn turns each weed detection into a window on the ground and schedules the valve
edges by distance along the flight path. It predicts where the spray will land from
the valve lag, the droplet drift and the current speed, and opens each nozzle at the
moment that puts the spray on the window.

Three trigger modes run side by side on three valve banks, in the same flight: a
timer that is set once when the weed is detected, from the speed at that moment; a
fixed lead distance that is right for one speed; and the full SpotOn prediction. The
first two are our own simplified baselines. An evaluator on the host computes where
each spray strip landed and how many weeds each mode hit.

The scheduler closes the valves when telemetry or the detector stops. The valve
driver closes them by itself at once when the scheduler process dies, and after 50 ms
when the scheduler is alive but silent. A killed driver or scheduler is restarted on
its own, and spraying continues.

## How we built it

- **QNX 8.0 guest (QEMU/KVM, x86_64).** Three processes written in C:
  - `boom`, a resource manager for `/dev/boom` with custom devctl commands, a blocking
    event stream, shared-memory valve registers and a watchdog.
  - `spraysched`, the scheduler: a message channel for input and an executor thread
    on a 1 ms pulse timer.
  - `bridge`, which receives MAVLink telemetry and detections over UDP and passes
    them on with QNX messages. The detection thread runs below telemetry with a
    sporadic-scheduling budget, as a guard against a flood of detections.
  - All three run as non-root users. Path permissions let only the scheduler drive
    the valves. SLM starts them in order and restarts the one that died.
- **Host PC.** PX4 SIH simulates the quadrotor. Python tools generate the field,
  render the camera view, detect weeds, record everything, and evaluate the spray
  strips against the true weed positions. Rerun shows the flight.
- The planning code is plain C, so the same source runs in the unit tests on the
  host and in the scheduler on QNX.

## Challenges we ran into

- Clock alignment between the simulator and the guest. Our first estimate of the
  clock offset was biased by tens of milliseconds, and the evaluator hid the bias
  because it used the same offset. We replaced the estimator and made the evaluator
  independent of it.
- The simulator loop ran about 2 % slower than wall-clock time, which looked like a
  speed error. We patched its pacing.
- Deciding what not to correct. The position estimate lags the true position by a
  few milliseconds, but detections are placed with the same estimate, so the error
  cancels and a correction would have made things worse.
- Our own fault injection found a hole in our fail-safe. Once SLM restarted only the
  killed scheduler, the new one was back before the driver's 50 ms watchdog expired,
  kept the watchdog quiet, and did not know about the valves its predecessor had
  opened. The driver now closes the valves the moment its client's connection closes,
  and a new scheduler starts by closing everything.
- The virtual test bed itself. Two time services were steering the host's clock
  against each other by up to 3 %, the simulated vehicle and the guest both followed
  it, and they disagreed about time by tens of milliseconds, so no early flight was
  usable. We took the test bed off that clock: the simulator is paced on the raw
  monotonic clock, the guest is told the frequency of its time stamp counter, and a
  check before and after every flight measures both clocks. After that the two agreed
  within half a millisecond.

## Accomplishments that we're proud of

`<fill from the QNX runs: hit rate of the full mode per profile, spray saved versus
blanket spraying, behaviour in the fault experiments>`

## What we learned

- Scheduling by distance is simple to state, and most of the work is in the details
  around it: clocks, coordinate frames and failure handling.
- A resource manager is a convenient shape for an actuator driver. Permissions,
  restart behaviour and the debugging interface (`cat /dev/boom/0`) come with it.

## What's next

- Measure a real valve and nozzle and replace the assumed lag and drift values.
- Wind, and a camera model with blur and lighting.
- Run on an embedded QNX target on a real airframe.

## Honesty notes (keep in the description)

- All results are from simulation.
- Valve lag and droplet drift are assumptions, not measurements.
