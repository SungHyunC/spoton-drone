# Devpost submission draft

- Title: **SpotOn: QNX-timed spot spraying for drones**
- Category: Robotics & Medical
- Bonus: Best use of QNX-specific Technologies (see the README section "QNX evidence")
- Built with: qnx, qemu, px4, mavlink, c, python, opencv, rerun

The numbers are those of the README's *Results* section (54 flights on the QNX guest,
commit `49fb382`). Add the links to the repository and to the video before submitting.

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

Most of the hard problems were in the test bed and in our own code, and we found them
by measuring.

- **The clocks of a virtual test bed.** Two time services were steering the host's
  clock against each other by up to 3 %. The simulated vehicle and the guest both
  followed it and disagreed about time by tens of milliseconds, so no early flight
  was usable. We took the test bed off that clock: the simulator is paced on the raw
  monotonic clock, the guest is told the frequency of its time stamp counter, and a
  check before and after every flight measures both clocks.
- **Stale time stamps.** The simulated autopilot often sent a position sample that
  was one 4 ms step old, with a stamp to match, and our clock alignment followed it
  for most of one flight. The bridge now aligns the clocks on `TIMESYNC` messages,
  which are stamped at the moment they are sent.
- **Two ground-truth frames.** The camera renderer and the evaluator each took their
  local origin from the first home position they received. The two differed by up to
  4.4 cm, differently in every flight, so the evaluator looked for the weeds a few
  centimetres away from where the camera had shown them. Both now use the
  estimator's own origin, and a check measures the difference in every recording.
- **Reading every missed weed.** We traced each weed that the first full set of
  flights missed and found three defects of our own: a finished spray window of the
  first lane swallowed weeds of the third, the safety margin did not reach sideways
  to the neighbouring nozzle, and neighbouring passes did not overlap. We fixed them
  and flew everything again from one clean commit. The first set is not part of the
  results.
- **A hole in our fail-safe**, found by our own fault injection. Once SLM restarted
  only the killed scheduler, the new one was back before the driver's 50 ms watchdog
  expired, kept the watchdog quiet, and did not know about the valves its
  predecessor had opened. The driver now closes the valves the moment its client's
  connection closes, and a new scheduler starts by closing everything.
- **Deciding what not to correct.** The position estimate lags the true position by
  a few milliseconds, but detections are placed with the same estimate, so the error
  cancels and a correction would have made things worse.
- **Following our own README.** Before submitting we cloned the repository into a new
  directory and followed the README step by step. That found two broken steps in the
  instructions and one more defect of the test bed. On the simulator's first start
  after a build, its clock fell 57 ms behind in one step. Our clock alignment uses
  time stamps that travel one way and could not tell that from a slower link, so the
  flight hit 29 of 69 weeds, and our clock check passed it. The simulator now catches
  up after a stall, and the check covers everything the alignment remembers. The 54
  recordings pass the wider check.

## Accomplishments that we're proud of

- **It runs on QNX 8.0 from end to end.** 54 recorded flights from one commit, with
  the scheduler, the valve driver and the bridge on the QNX guest, flown and evaluated
  by one script.
- **The timing holds while the speed changes.** In 18 flights over six speed profiles
  the full mode hit 1,104 of 1,116 weeds (98.9 %). In the same flights our timer
  baseline hit 78.7 % and our fixed-distance baseline 24.7 %. All three used about
  97 % less spray than blanket spraying.
- **The scheduler's own share of the error is under a centimetre.** Between each valve
  command and the plan the p95 was 0.17 to 0.92 cm, and at most 1.29 cm in 2,870
  commands.
- **Faults end with closed valves.** We killed the valve driver, the scheduler and the
  detector in mid-spray, froze the scheduler and cut the telemetry, 36 flights in all.
  A valve that the driver had to close on its own sprayed at most 30 ms outside its
  window, and the safety invariant (no valve open on stale telemetry) was never
  violated. With a CPU load on every core below the executor's priority, all 186
  weeds were still hit.
- **We report what did not work.** One of our seven targets was missed: the edge error
  (p95 7 to 10 cm against 5 cm), mostly from the valve jitter we assume and from the
  error of the position estimate. The detection-flood experiment showed no difference
  between our sporadic-budget design and a plain FIFO receiver, so we claim none. A
  killed scheduler loses the windows it had planned (4 of 69 weeds in those flights),
  and the blanket fallback sprays beyond the ends of the field.

## What we learned

- Scheduling by distance is simple to state, and most of the work is in the details
  around it: clocks, coordinate frames and failure handling.
- A resource manager is a convenient shape for an actuator driver. Permissions,
  restart behaviour and the debugging interface (`cat /dev/boom/0`) come with it.

## What's next

- Measure a real valve and nozzle and replace the assumed lag and drift values.
- An acceleration term in the landing prediction, and a margin that follows the
  measured valve jitter.
- Wind, and a camera model with a lens and changing light.
- Tell the scheduler where the field ends, so that the blanket fallback stops there.
- Run on an embedded QNX target on a real airframe.

## Honesty notes (keep in the description)

- All results are from simulation.
- Valve lag and droplet drift are assumptions, not measurements.
