# Devpost submission draft

- Title: **SpotOn: distance-domain actuation on QNX** (40 characters; Devpost allows 60,
  so the README's longer title does not fit)
- Tagline: *A valve must act as a target seen upstream passes it. On QNX 8.0, SpotOn
  times every valve edge by distance along the track: a spray drone hits weeds, a belt
  sorter ejects defects.*
- Category: Robotics & Medical
- Bonus: Best use of QNX-specific Technologies (see the README section *QNX evidence*)
- Codelab: https://github.com/SungHyunC/spoton-drone/tree/main/codelab
- Video (2:54, public on YouTube): https://youtu.be/2QsVePLtRvc
- Built with: qnx, qemu, px4, mavlink, c, python, opencv, rerun, conveyor, real-time

The numbers are those of `docs/RESULTS.md`: 54 drone flights (commit `49fb382`) and
31 sorter runs (commit `09554bc`), all on the QNX guest. Put the links to the
repository and to the video in Devpost's fields before submitting.

## Inspiration

Spot spraying puts herbicide on the weed and not on the crop or the soil. On a drone
the hard part is timing. At 7 m/s a valve that opens 10 ms late moves the spray by
7 cm, and the right moment changes whenever the drone changes speed. Optical sorters
have the same problem on a conveyor: a camera sees a defect, and an air jet further
down the belt has to hit it as it passes. We wanted to see how far careful scheduling
on a real-time operating system can take this, and whether one core can serve both.

## What it does

SpotOn turns each detection into a window along the track and schedules the valve
edges by distance, not by time. Every 1 ms it predicts where an opening valve's effect
would land, from the valve lag, the time the spray or the air pulse takes to arrive,
and the current speed, and it opens each valve at the moment that puts the effect on
the window.

Two scenes run on the same QNX binaries; only a configuration file differs:

- **Spray drone:** four nozzles under a PX4 SIH quadrotor that flies three lanes over a
  field at 3 to 7 m/s, with weeds among the crop plants.
- **Conveyor sorter:** eight air jets over a belt that runs at 1 to 3 m/s, stops and
  restarts, with defects among good items. A belt simulator with an encoder takes
  PX4's place on the same MAVLink ports.

Three trigger modes run side by side on three valve banks, in the same run: a timer
that is set once when the target is detected, from the speed at that moment; a fixed
lead distance that is right for one speed; and the full SpotOn prediction. The first
two are our own simplified baselines. An evaluator on the host computes where each
spray strip or air pulse landed and how many targets each mode hit.

The scheduler closes the valves when telemetry or the detector stops. The valve
driver closes them by itself at once when the scheduler process dies, and within its
watchdog time (50 ms on the drone, 20 ms on the sorter) when the scheduler is alive but
silent. A killed driver or scheduler is restarted on its own, and the work continues.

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
- **Host PC.** PX4 SIH simulates the quadrotor; for the sorter, a belt simulator sends
  the belt's encoder position as MAVLink. Python tools generate the field or the belt,
  render the camera view, detect the targets, record everything, and evaluate the
  spray strips and air pulses against the true positions. Rerun shows a run.
- The planning code is plain C, so the same source runs in the unit tests on the
  host and in the scheduler on QNX.
- A codelab, *A fail-safe actuator device with a QNX resource manager*, builds the
  core of `boom` from scratch in one file of about 170 lines, checked step by step on
  the QNX 8.0 target.

## Why QNX

We make no speed claims. These are properties of the design that QNX's architecture
gives us:

- **A valve cannot outlive its controller.** The valve driver is a resource manager,
  and the scheduler drives the valves through an open file. However the scheduler
  dies, the kernel closes that file, and the driver's close handler shuts every valve
  at once, with no timeout.
- **Priorities decide.** The 1 ms executor is a FIFO thread above the network stack;
  lower-priority work cannot preempt it, and the scheduler serves each message at its
  sender's priority.
- **Only what died restarts.** SLM restarts the process that died, and only that one.
  The valve state lives in shared memory, so a restarted driver closes the valves its
  predecessor left open.
- **Least privilege.** The processes drop root after taking the abilities they need,
  and only one group may drive a valve.

## Challenges we ran into

Most of the hard problems were in the test bed and in our own code, and we found them
by measuring.

- **The clocks of a virtual test bed.** Two time services were steering the host's
  clock against each other by up to 3 %. The simulated vehicle and the guest both
  followed it and disagreed about time by tens of milliseconds, so no early flight
  was usable. We took the test bed off that clock: the simulator is paced on the raw
  monotonic clock, the guest is told the frequency of its time stamp counter, and a
  check before and after every run measures both clocks.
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
- **A belt that seemed to stop.** Our belt simulator first computed the encoder's
  speed from the counts of the last 10 ms. When the simulator itself ran late, that
  window was empty, the speed read zero, and the scheduler, as designed, closed the
  windows of a stopped belt: a development run ejected 27 of 40 defects. The encoder
  now keeps its last reading from before the window.
- **A test bed that shares its PC.** The camera, the detector and the belt run on the
  host, so other work on the PC can stall them. In one development run the host
  stalled for 1.1 s and the detector never reported 6 of 35 defects, which no trigger
  mode can eject. The experiment runner now waits for a quiet host before each run,
  and the summary names every run in which the detector missed a defect.

## Accomplishments that we're proud of

- **It runs on QNX 8.0 from end to end, in two scenes.** 54 recorded drone flights and
  31 sorter runs, each scene from one commit, with the scheduler, the valve driver
  and the bridge on the QNX guest, run and evaluated by one script. The sorter needed
  no change to the QNX code.
- **The timing holds while the speed changes.** In 18 drone flights over six speed
  profiles the full mode hit 1,104 of 1,116 weeds (98.9 %). In the same flights our
  timer baseline hit 78.7 % and our fixed-distance baseline 24.7 %. All three used
  about 97 % less spray than blanket spraying. On the belt, in 21 runs at 1 to 3 m/s
  with speed steps, a ramp and a stop, the full mode ejected 726 of 728 defects
  (99.7 %), the timer 95.2 % and the fixed distance 73.1 %. The two that full missed
  passed while other work on the PC had stalled the guest.
- **The scheduler's own share of the error is under a centimetre.** Between each valve
  command and the plan the p95 was 0.17 to 0.92 cm, and at most 1.29 cm in 2,870
  commands.
- **Faults end with closed valves.** We killed the valve driver, the scheduler and the
  detector in mid-spray, froze the scheduler and cut the telemetry, 36 drone flights
  in all. A valve that the driver had to close on its own sprayed at most 30 ms
  outside its window, and the safety invariant (no valve open on stale telemetry) was
  never violated. With a CPU load on every core below the executor's priority, all
  186 weeds were still hit. On the belt we killed or froze the scheduler while a jet
  was open, in 10 runs. The driver closed the jets at once when the scheduler died,
  and 20.0 to 27.8 ms after its last message when it froze (limit 30 ms); a jet stayed
  open at most 19 ms past its window. The safety invariant held in all 31 belt runs.
- **We report what did not work.** Drone: 6 of our 7 targets were met. The missed one,
  an edge error p95 of at most 5 cm (we measured 7 to 10 cm), is out of reach with the
  valve jitter we assume: 5 ms alone is 4.9 cm at 5 m/s, and the scheduler's own share
  is under 0.4 cm. Sorter: all 7 of its targets, set before the runs, were met. The
  detection-flood experiment showed no difference between our sporadic-budget design
  and a plain FIFO receiver, so we claim none. A killed scheduler loses the windows it
  had planned (4 of 69 weeds in those flights). On the belt it lost 2 of 40 defects:
  the one under the jets and one that the camera reported while SLM restarted the
  scheduler. The blanket fallback sprays beyond the ends of the field.

## What we learned

- Scheduling by distance is simple to state, and most of the work is in the details
  around it: clocks, coordinate frames and failure handling.
- The abstraction carried over. A belt is a vehicle that moves along one axis, so the
  sorter took a configuration file and a belt simulator, not new QNX code.
- A resource manager is a convenient shape for an actuator driver. Permissions,
  restart behaviour and the debugging interface (`cat /dev/boom/0`) come with it, and
  the fail-safe is one handler: our codelab teaches exactly that.

## What's next

- Measure a real valve and nozzle and replace the assumed lag and drift values.
- An acceleration term in the landing prediction, and a margin that follows the
  measured valve jitter.
- Wind, and a camera model with a lens and changing light.
- Tell the scheduler where the field ends, so that the blanket fallback stops there.
- For the sorter: read the encoder directly through a QNX resource manager instead of
  MAVLink, and widen the valve masks beyond eight jets.
- Run on an embedded QNX target with real hardware.

## Honesty notes (keep in the description)

- All results are from simulation: the drone, the belt, the items, the camera and the
  valves are simulated; the QNX side runs in a QEMU/KVM virtual machine.
- Valve lag, droplet drift and the air-jet model are assumptions, not measurements.
  The drone's valve (60 ms to open) is slower than published nozzle valves, which
  makes the timing harder, not easier.
