# Results

Every figure of SpotOn's two scenes, how it was produced, and what it rests on. The
README gives the summary; this page has the tables and what the runs show. Both scenes
ran the same QNX binaries, the scheduler, the valve driver and the bridge, on the QNX
8.0 guest. Everything is simulated (*Assumptions and limitations* below).

- [Drone scene (E1 to E10)](#drone-scene-e1-to-e10)
- [Sorter scene (S1 to S4)](#sorter-scene-s1-to-s4)
- [Reproduce the experiments](#reproduce-the-experiments)
- [Assumptions and limitations](#assumptions-and-limitations)

The drone part moved here from the README on 2026-12-09.

## Drone scene (E1 to E10)

54 flights, all flown from one commit (`49fb382`, clean work tree) with the scheduler,
the valve driver and the bridge on the QNX 8.0 guest:

- 18 for the trigger modes (E1 to E3): six speed profiles, each on three generated
  fields;
- 36 with an injected fault, or with one of our own design choices switched off (E4 to
  E10).

`python -m spoton.report` wrote the tables. All of them, with every counter, are in
[`experiments/summary/summary.md`](../experiments/summary/summary.md).

After these flights we changed how the simulator makes up for a stall, and widened
the evaluator's check of the simulated clock ([*Test bed clocks*](CLOCKS.md#test-bed-clocks)). The recordings were
then evaluated again: all 54 pass the wider check, and no other number changed.

**These are simulation results.** The vehicle is simulated, and the valve lag, the
valve jitter and the droplet drift are assumptions (*Assumptions and limitations*). A
weed counts as hit when the spray strips cover at least 90 % of its disc. The evaluator
places the strips on the simulator's true trajectory with the assumed valve and drift;
the scheduler only ever sees the autopilot's estimate.

### Trigger modes (E1 to E3)

The three modes run in the same flight, on three valve banks, with the same detections.

![Share of weeds hit, by speed profile and trigger mode](../experiments/summary/hit_rate.png)

| exp | speed profile | flights | `full` (SpotOn) | `distance` | `time` | `full`: spray saved against blanket |
|---|---|---|---|---|---|---|
| E1 | constant 3 m/s | 3 | **100.0 %** | 14.4 % (12.7-15.9) | 94.6 % (94.2-95.2) | 96.9 % (96.6-97.1) |
| E1 | constant 5 m/s | 3 | **100.0 %** | 53.0 % (49.3-58.2) | 93.6 % (91.9-94.5) | 96.8 % (96.6-97.0) |
| E1 | constant 7 m/s | 3 | **96.3 % (93.5-98.2)** | 11.0 % (8.7-14.5) | 89.5 % (85.5-92.7) | 96.9 % (96.7-97.1) |
| E2 | step 7 to 3 m/s | 3 | **99.0 % (97.1-100.0)** | 12.3 % (11.3-13.0) | 70.9 % (67.3-75.8) | 97.0 % (96.8-97.5) |
| E2 | step 3 to 7 m/s | 3 | **98.4 % (95.2-100.0)** | 14.9 % (10.1-20.0) | 79.9 % (77.4-84.1) | 96.9 % (96.6-97.1) |
| E3 | ramp 3 to 7 m/s | 3 | **100.0 %** | 43.8 % (38.7-49.1) | 43.7 % (37.1-49.1) | 96.8 % (96.5-97.0) |

Share of weeds hit: mean over the flights of a row, with the lowest and the highest
flight in brackets. Each row is three flights over 186 weeds in all. The speed in a
profile's name is the commanded one; the simulated vehicle flew the lanes of the three
constant profiles at a median of 3.1, 5.2 and 7.3 m/s.

A flight does not repeat to the weed. It runs in real time, and the autopilot's
position estimate wanders differently every time. We flew the three ramp flights three
more times, in fresh-clone checks of the README. Each time `full` hit 185 of the 186
weeds, where the flights of the table hit all of them. For two of the three we looked
at the miss: a different weed each time, covered 88 % and 87 % where 90 % counts as a
hit. In the evaluator's jitter draw the valve opens 11.8 ms late over the first and
closes 12.4 ms early over the second. The first weed had the same draw in the table's
flight and was 95 % covered there. The second had a milder draw there: the evaluator
deals the draws by each nozzle's count of sprays, and in the table's flight that
nozzle had sprayed once more before it reached the weed. The repeated flights are not
part of the table.

- **`full` hit 1,104 of 1,116 weeds (98.9 %).** Every weed at 3 and 5 m/s and in the
  ramp, 96.3 % at 7 m/s, and 98.4 % and 99.0 % in the flights with a speed step.
- **`time` keeps up only while the speed holds:** 94.6 %, 93.6 % and 89.5 % at constant
  3, 5 and 7 m/s, 79.9 % and 70.9 % with a speed step, and 43.7 % in the ramp (878 of
  1,116 in all). Its timer is set when the camera first sees the weed, about 5 m
  ahead, from the speed at that moment. In the ramp the vehicle is faster by the time
  it arrives, and the spray lands a median 11 to 12 cm late.
- **`distance` is right at one speed, and only nearly.** Its lead is the lag and drift
  correction for 5 m/s. Against the plan its edges land a median of about 30 cm early
  at 3 m/s and about 50 cm late at 7 m/s. At 5 m/s they are still about 10 cm late.
  About 7 cm of that is the age of the position, which this mode takes as last
  reported and does not carry forward to the present; the rest is the vehicle flying
  5.2 m/s where the lead was computed for 5.0. It hit 14.4 %, 53.0 % and 11.0 % at the
  three constant speeds (276 of 1,116 in all).
- **All three spray the same amount,** 96.2 % to 97.5 % less than blanket spraying of
  the same flight (`full`: 0.05 to 0.14 L per flight against 1.7 to 4.1 L). The modes
  differ in where the spray lands, not in how much there is.
- Crop plants that stand next to a weed are sprayed with it: 84 to 104 of the roughly
  3,780 crop plants of a field with `full`, 104 to 151 with `distance`.

![Where the spray landed in one stretch of a flight, one strip per trigger mode](media/spraymap.png)

*A 12 m stretch of the first lane of a ramp flight (`E3-ramp3to7-s1`). The vehicle
passes it at 4.3 to 4.8 m/s, accelerating. Blue is where the spray landed by the plant
model; a green ring is a weed that was hit, a red ring one that was missed. `full` hits
all 16 weeds of the stretch. `distance` is close to the 5 m/s it is tuned for here and
hits 13. `time` sprays a median 15 cm late and hits 6. Whole flight: 69, 30 and 31 of
69 weeds. Drawn by `python -m spoton.spraymap`.*

**The weeds that `full` missed.** There are 12 in the 18 flights, 10 of them sprayed at
more than 7 m/s. We traced each one (`docs/progress/M5.md`). In 11, the largest part of
the miss was the valve jitter that the evaluator assumes: a draw of 7 to 12 ms on one
edge, which is 6 to 10 cm on the ground, against a margin of 5 cm around the weed. In
the twelfth, in the acceleration of a speed step, it was the position estimate, which
changed by 4 cm between seeing the weed and spraying it. In that miss and in one
other in the same acceleration, the planner's assumption that the speed stays the same
while the valve opens and the droplets fall cost a further 3 to 4 cm.

### Targets

We set these targets before measuring (docs/SPEC.md, section 10.3) and did not change
them. Each is judged on the mean over the flights of a row.

| target | measured | met |
|---|---|---|
| E1: `full` hits at least 95 % of the weeds at every speed | const3 100.0 %, const5 100.0 %, const7 96.3 % (93.5-98.2) | yes |
| E1: `full` edge error p95 at most 5 cm at every speed | const3 7.06 (5.79-8.32) cm (on the estimate: 2.84 cm); const5 8.21 (7.65-8.67) cm (on the estimate: 4.80 cm); const7 9.79 (9.18-10.24) cm (on the estimate: 7.08 cm) | **no** |
| E2, E3: `full` hits at least 90 % of the weeds while the speed changes | step7to3 99.0 % (97.1-100.0), step3to7 98.4 % (95.2-100.0), ramp3to7 100.0 % | yes |
| E4: `full` under CPU load is no worse than the E1 flights (const5): mean hit rate not below their lowest, mean strip centre p95 not above their highest | hit rate 100.0 % against 100.0 %; strip centre p95 5.24 (4.69-5.95) cm against 5.48 (4.46-6.48) cm | yes |
| E8 hang: the valve driver closes the valves within watchdog_ms + 10 ms (60 ms) of the frozen scheduler's last message | longest silence before the valves closed: 59.0 ms | yes |
| E8 kill: no spray outside the plan when the scheduler dies | valves open past their windows for 0 ms; the driver closed them 1.0 time(s) per run | yes |
| All runs: no valve open while telemetry is stale (safety invariant) | 0 violations in 54 runs | yes |

Six of the seven targets are met. The edge error in E1 is not: its p95 is 7 to 10 cm
against a target of 5 cm, and the next section shows what it is made of. E5, E6, E7, E9
and E10 have no target; their results are reported as measured further down.

### What the edge error is made of

The edge error is the distance along the track between where a spray strip begins or
ends and where the plan put that edge. For `full` in the constant-speed flights (E1),
p95 in cm, built up in three steps:

| profile | commands against the plan, p95 (cm) | landing against the plan, on the estimate, p95 (cm) | landing against the plan, on the true trajectory, p95 (cm) | strip centre against the weeds, p95 (cm) |
|---|---|---|---|---|
| const3 | 0.18 (0.17-0.19) | 2.84 (2.52-3.20) | 7.06 (5.79-8.32) | 4.85 (3.77-5.98) |
| const5 | 0.29 (0.27-0.32) | 4.80 (4.13-5.30) | 8.21 (7.65-8.67) | 5.48 (4.46-6.48) |
| const7 | 0.38 (0.36-0.40) | 7.08 (6.44-7.89) | 9.79 (9.18-10.24) | 6.06 (5.80-6.30) |

- **The scheduler: under 1 cm.** *Commands against the plan* applies the planner's own
  model to every command at the time the valve driver stamped it. What it contains is
  the clock alignment, the extrapolation of the telemetry and the 1 ms tick: p95 0.18
  to 0.38 cm here, 0.17 to 0.92 cm over all 18 flights, and at most 1.29 cm for any of
  their 2,870 commanded edges.
- **The assumed valve: 3 to 7 cm.** *On the estimate* adds the valve as the evaluator
  models it. Its random jitter (standard deviation 5 ms, an assumption) alone gives a
  p95 of 1.96 × 5 ms × speed, which is 2.9, 4.9 and 6.9 cm at 3, 5 and 7 m/s.
- **The position estimate: the rest.** *On the true trajectory* adds the error of the
  autopilot's estimate against the simulator's ground truth, which the scheduler never
  sees. The part of that error that is the same when a weed is seen and when it is
  sprayed moves the edge against the plan but not the spray against the weed. That is
  why the strip centres (last column) are closer to the weeds than the edges are to
  the plan.

With the valve we assume, the 5 cm target is out of reach from 5 m/s up whatever the
scheduler does, and the error of the estimate puts it out of reach at 3 m/s as well. We
kept the target and the assumption, and report the target as missed.

### Faults and design ablations (E4 to E10)

Mode `full`. E4 and E5 each compare two configurations of SpotOn: the design, and the
same system with one of our choices switched off.

| exp | variant | flights | `full` hit rate | spray outside the plan (m) | valves open past their window (ms) | failsafe time (ms) | closed by the driver (times per flight) |
|---|---|---|---|---|---|---|---|
| E4 | design | 3 | 100.0 % | 1.03 (0.53-1.77) | 0 | 0 | 0 |
| E4 | ablation | 3 | 2.7 % (1.6-3.6) | 0.20 (0.00-0.43) | 17 (0-30) | TEL_STALE 100 (0-300), DET_STALE 2400 (0-3600) | watchdog 0.7 (0.0-1.0) |
| E5 | design | 3 | 100.0 % | 0.91 (0.50-1.71) | 0 | TEL_STALE 100 (0-300) | 0 |
| E5 | ablation | 3 | 100.0 % | 0.72 (0.49-1.13) | 0 | TEL_STALE 133 (0-398) | 0 |
| E6 | driver killed | 5 | 98.6 % | 0.55 (0.53-0.57) | 0 | TEL_STALE 80 (0-300) | 0 |
| E7 | fallback `stop` | 3 | 65.2 % | 0.07 | 0 | DET_STALE 43334 (43299-43401) | 0 |
| E7 | fallback `blanket` | 3 | 100.0 % | 566.33 (565.78-566.75) | 0 | DET_STALE 43333 (43300-43399) | 0 |
| E8 | `kill` | 5 | 94.2 % | 0.65 (0.49-0.84) | 0 | TEL_STALE 40 (0-200) | scheduler gone 1.0 |
| E8 | `hang` | 5 | 95.7 % | 1.02 (0.65-1.27) | 15 (8-23) | TEL_STALE 365 (324-408) | watchdog 1.0 |
| E10 | telemetry cut | 3 | 100.0 % | 0.49 (0.41-0.53) | 0 | TEL_STALE 267 (200-300) | 0 |

Mean over the flights of a row, with the lowest and the highest flight in brackets.

How to read the columns:

- *Spray outside the plan* is the length of spray strip, one nozzle band wide, that
  landed on ground no weed asks for. The three flights without a fault at this speed
  (E1, 5 m/s) have 0.5 to 2.1 m of it: the ground between two weeds that are too close
  for the valve to close in between, strips of a neighbouring nozzle whose margin a
  weed just reaches, and the edge errors of the previous section.
- *Valves open past their window* is the time that a valve the driver had to close on
  its own went on spraying ground outside every window.
- *Failsafe time* is how long the scheduler reported a failsafe state. In E4, E5 and E6
  all of it was counted on the ground, before take-off or after landing, when the
  status stream is already or still running and the telemetry or the detector is not.
  In E7, E8 and E10 it is the reaction to the fault.
- *Closed by the driver* counts how often the running valve driver closed valves
  without a command from the scheduler: by its watchdog, or because the scheduler's
  connection closed. A restarted driver that closes what its predecessor left open
  (E6) is not in this column.

What the flights show:

- **E4, CPU load.** A load at priority 15 on all four CPUs of the guest starts just
  after the beginning of every lane and runs past its end. With the executor at its
  design priority (60), all 186 weeds were hit, as in the three flights without load.
  With the executor below the load (priority 12), the scheduler hardly ran, and 5 of
  186 weeds were hit. In two of those three flights it went silent with valves open,
  and the valve driver's watchdog closed them after 55 and 58 ms of silence (design
  limit 60 ms: 50 ms plus the 10 ms period of its check). By then they had sprayed 20
  and 30 ms of ground outside their windows.
- **E5, detection flood.** 20,000 well-formed detections per second, of a class the
  planner ignores, arrive for 15 s, nearly the whole second lane. Both configurations
  hit all 186 weeds and dropped no detection. The experiment showed no difference
  between the sporadic budget and a plain FIFO receiver above telemetry, and we claim
  none.
- **E6, valve driver killed** while it sprays, five times on the same field. SLM
  restarted the driver. The new driver found valves open that it had not opened and
  closed them. The scheduler, which retries a lost driver every 10 ms, reached the new
  one and opened what its plan wanted. No valve stayed open past its window. The weed
  under the boom at that moment was missed all five times, 76 to 80 % covered: the
  close and the new open command cost the assumed valve, which is slower to open than
  to close, about 20 ms of spray, and that is 10 cm at 5 m/s. The other 68 weeds were
  hit.
- **E7, detector killed** in the second lane, three times with each fallback.
  - `stop`: the scheduler finished the windows it had, for the weeds the camera had
    already reported, and kept every valve closed for the rest of the flight (43 s).
    45 of 69 weeds were hit, the same 45 in all three flights. The other 24 lay,
    wholly or in part, on ground that the boom reached only after the detector had
    died.
  - `blanket`: from that moment all four nozzles stayed open wherever the vehicle moved
    faster than 0.5 m/s. All 69 weeds were hit, with 1.92 L of spray instead of the
    0.08 L of the same flight without the fault (all nozzles open over the whole field
    would be 2.41 L), and more than 2,000 crop plants were sprayed instead of about
    100. The scheduler does not know where the field ends, so this includes the
    run-out and the run-in beyond the ends of the lanes.
- **E8, scheduler killed or frozen** while it sprays, five times each.
  - `kill`: the valve driver saw the scheduler's connection close and shut the open
    valves at once; none sprayed outside a window. SLM restarted the scheduler, the
    bridge gave it the run again, and it sprayed every weed that the camera reported
    from then on. The windows that the old scheduler had planned were lost with it: the
    four weeds under and just ahead of the boom were missed, the same four in all five
    flights (65 of 69).
  - `hang` (frozen for 300 ms): the driver's watchdog closed the valves 50 to 59 ms
    after the scheduler's last message (design limit 60 ms). By then they had sprayed
    8 to 23 ms of ground outside their windows. When the scheduler ran again its
    telemetry was 0.3 s old; it stayed in the telemetry failsafe until fresh samples
    arrived and then went on. Three of those four weeds were missed (66 of 69).
- **E10, telemetry cut for 300 ms** in the second lane, three times. The scheduler
  went into the telemetry failsafe for 0.2 to 0.3 s and left it when samples arrived
  again. No valve was open and no window fell into the gap, so nothing had to be
  closed and all 69 weeds were hit. The experiment shows the failsafe engaging, but
  not what a cut costs when it falls on a weed.
- **Safety invariant.** The scheduler counts every tick in which a valve of its plan
  is open while its telemetry is stale. The count is 0 in all 54 flights.

### Calibration error (E9)

One recorded flight (`E1-const5-s1`, 69 weeds) is evaluated again with a valve and a
spray that differ from what the planner was configured for. The commands are those of
the flight; only the evaluator's model of the valve and the droplets changes.

| true valve and spray | `full` hit rate | strip centre p95 (cm) | edge p95 (cm) | on-edge mean (cm) |
|---|---|---|---|---|
| as configured | 100.0 % | 5.51 | 8.67 | 2.16 |
| drift constant 30 % shorter | 15.9 % | 23.15 | 23.19 | -16.77 |
| drift constant 30 % longer | 13.0 % | 23.3 | 26.98 | 21.08 |
| valve lag 20 ms shorter | 43.5 % | 14.3 | 14.61 | -8.34 |
| valve lag 20 ms longer | 37.7 % | 14.18 | 18.5 | 12.68 |
| as configured, no valve jitter | 100.0 % | 2.83 | 5.7 | 1.7 |

*On-edge mean* is where the spray strips begin against the plan, on average; positive
is late.

- A drift constant that is 30 % off is 36 ms, and the vehicle, which flew this profile
  at about 5.2 m/s, covers 19 cm in that time. A valve lag that is 20 ms off is 10 cm.
  The margin around a weed is 5 cm, so the hit rate falls to 13 to 16 % and to 38 to
  44 %.
- Without the assumed valve jitter the edge error p95 is 5.7 cm instead of 8.7 cm.
- SpotOn's timing is only as good as its calibration. On a real sprayer the valve lag
  and the drift would have to be measured; we have not done that.

### A check flight on the sorter's commit

The sorter changed host code that the drone shares: the mission, the perception, the
recorder, the evaluator, the report, the experiment runner and the configuration
loader. The simulator's catch-up after a stall changed too (above). The QNX code and the drone's configuration values did not change.
To see whether the drone's numbers hold, we flew `E1-const5-s1` again on the sorter's
commit (`09554bc`), over the same field with the same command. This flight is a check
and is not part of the tables above.

| mode | published flight (`49fb382`) | check flight (`09554bc`) |
|---|---|---|
| `full` (SpotOn) | 69 of 69 weeds, edge error p95 8.67 cm | 69 of 69 weeds, edge error p95 8.15 cm |
| `time` | 65 of 69 | 64 of 69 |
| `distance` | 34 of 69 | 11 of 69 |

`full` and `time` hold. `distance` hit far fewer weeds. Its lead is computed for
5.0 m/s (*Trigger modes* above), so its result depends on the speed that the vehicle
actually flies. The check flight flew its lanes at a median of 5.34 m/s, faster than
any of the 39 published flights with the constant 5 m/s profile (5.12 to 5.24 m/s).
The edges of `distance` landed a median 17.5 cm late, against 12.1 cm in the published
flight. We did not fly it again.

### What is not reported

No timing or performance figure of the operating system, and no comparison between
operating systems. Every comparison above is between SpotOn's own trigger modes or
between two of its own configurations. The times in the fault section are those of
SpotOn's own mechanisms (its watchdog, its failsafes, its valve model). The counters
that the scheduler keeps about itself are listed in `experiments/summary/summary.md` as
self-diagnostics; they were counted on a virtual machine inside a virtual machine and
say nothing about the operating system.

## Sorter scene (S1 to S4)

31 runs, all from one commit (`09554bc`, clean work tree), with the scheduler, the
valve driver and the bridge on the QNX 8.0 guest. They are the drone scene's binaries;
only the guest's configuration file was the sorter's (`scripts/qnx_scene.sh sorter`).
The belt simulator, the items, the camera and the detector ran on the host. What the
scene is, how a belt maps onto the drone's track and what is assumed:
[`SORTER.md`](SORTER.md), where the experiments and their targets were written before
these runs.

- 21 for the trigger modes (S1 to S3): seven belt speed profiles, each on three
  generated belts;
- 10 with the scheduler killed or frozen while a jet was open (S4).

`python -m spoton.report --runs-dir experiments/runs_sorter --out
experiments/summary_sorter` wrote the tables. All of them, with every counter, are in
[`experiments/summary_sorter/summary.md`](../experiments/summary_sorter/summary.md).
Every run passed the checks of the test bed: the guest's clock before the run, and in
its recording the belt simulator's clock (-3 to +3 ppm against the host's raw clock, at
most 0.19 ms from a straight line) and the ground-truth frame (within 0.05 cm). No run
was set aside. The detector on the host reported every defect in every run.

**These are simulation results.** The belt, the items, the camera and the air jets are
simulated, and the jets' lag and jitter, the air pulse's flight and the belt drive are
assumptions. A defect counts as ejected when the open jets cover at least 90 % of its
disc. The evaluator places each jet's strip on the belt's exact travel with the assumed
valve; the scheduler only ever sees the encoder.

### Trigger modes (S1 to S3)

![Share of defects ejected, by belt speed profile and trigger mode](../experiments/summary_sorter/hit_rate.png)

| exp | belt speed | runs | `full` (SpotOn) | `distance` | `time` | `full`: edge error p95 (cm) |
|---|---|---|---|---|---|---|
| S1 | constant 1 m/s | 3 | **97.7 % (93.1-100.0)** | 97.7 % (93.1-100.0) | 97.7 % (93.1-100.0) | 0.27 (0.11-0.56) |
| S1 | constant 2 m/s | 3 | **100.0 %** | 78.2 % (72.5-82.9) | 100.0 % | 0.28 (0.23-0.37) |
| S1 | constant 3 m/s | 3 | **100.0 %** | 34.5 % (31.0-40.0) | 100.0 % | 0.35 (0.34-0.35) |
| S2 | step 3 to 1 m/s | 3 | **100.0 %** | 68.8 % (57.1-79.3) | 90.9 % (86.2-95.0) | 0.39 (0.31-0.50) |
| S2 | step 1 to 3 m/s | 3 | **100.0 %** | 68.7 % (65.5-75.0) | 90.4 % (89.7-91.4) | 0.55 (0.29-0.91) |
| S2 | ramp 1 to 3 m/s | 3 | **100.0 %** | 77.3 % (72.5-80.0) | 98.1 % (94.3-100.0) | 0.27 (0.24-0.31) |
| S3 | 2 m/s, stops for 2 s | 3 | **100.0 %** | 86.1 % (79.3-91.4) | 88.6 % (82.9-93.1) | 0.24 (0.20-0.26) |

Share of defects ejected: mean over the runs of a row, with the lowest and the highest
run in brackets. The three belts of a row carry 40, 35 and 29 defects among 251, 226
and 206 good items. Edge error: where a jet's strip begins or ends on the belt against
where the plan put that edge; the larger of the two p95 of a run.

- **`full` ejected 726 of the 728 defects (99.7 %).** The two it missed passed the jets
  in a run in which the guest stalled, and no mode ejected them (*Two runs with a
  stalled guest* below). In the same runs `time` ejected 693 (95.2 %) and `distance`
  532 (73.1 %).
- **`time` keeps up while the speed holds.** At constant speed it ejected what `full`
  ejected. Its timer is set when the camera sees the defect, 0.59 m before the jets,
  from the speed at that moment, so a change of speed in between moves its air pulse:
  90.9 % and 90.4 % with a speed step, 98.1 % in the slower change of the ramp, and
  88.6 % when the belt stopped for 2 s. The belt drive needs about 2 m of belt to
  change its speed, or to stop and start again (2 m/s², an assumption); every defect
  that `time` missed in S2 and S3 reached the jets within those 2 m or less than half a
  metre after them.
- **`distance` misses even at its own speed.** Its lead is right for 2 m/s, but it takes
  the encoder position as last reported, 6 to 7 ms old by the time it acts, and does not
  carry it forward. Its edges land a median 1.2 to 1.3 cm late at 2 m/s and 2.5 cm late
  at 3 m/s; at 1 m/s a lead that is too long for that speed and the age of the position
  cancel. The sorter's plan allows a margin of 0.5 cm around a defect of 5 to 9 cm, and
  1.3 cm is enough to leave more than a tenth of a small defect uncovered: it ejected
  78.2 % at 2 m/s and 34.5 % at 3 m/s.
- **The jets were open about equally long in all three modes** (2.5 to 2.6 s summed
  over the jets of a bank at 2 m/s, for example). The modes differ in where the air
  lands, not in how much there is.
- **Good items hit: 2.3 to 2.7 % in every mode.** A jet is 10 cm wide and opens over the
  whole width of every band a defect touches, so good items beside a defect are hit
  even when the timing is exact. This number is about the jet pitch, not about timing,
  and has no target.

### Targets

We set these targets before the runs ([`SORTER.md`](SORTER.md#experiments-and-targets))
and did not change them. Each is judged on the mean over the runs of a row.

| target | measured | met |
|---|---|---|
| S1: `full` ejects at least 95 % of the defects at every belt speed | const1 97.7 % (93.1-100.0), const2 100.0 %, const3 100.0 % | yes |
| S1: `full` jet edge error p95 at most 1 cm at every belt speed | const1 0.27 (0.11-0.56) cm; const2 0.28 (0.23-0.37) cm; const3 0.35 (0.34-0.35) cm | yes |
| S2: `full` ejects at least 90 % of the defects while the belt speed changes | step3to1 100.0 %, step1to3 100.0 %, ramp1to3 100.0 % | yes |
| S3: `full` ejects at least 90 % of the defects when the belt stops and restarts | stop2 100.0 % | yes |
| S4 hang: the valve driver closes the jets within watchdog_ms + 10 ms (30 ms) of the frozen scheduler's last message | longest silence before the jets closed: 27.8 ms | yes |
| S4 kill: no jet outside the plan when the scheduler dies | jets open past their windows for 0 ms; the driver closed them once per run | yes |
| All runs: no jet open while telemetry is stale (safety invariant) | 0 violations in 31 runs | yes |

All seven targets are met.

### What the edge error is made of (S1)

`full` in the constant-speed runs, p95 in cm, built up as for the drone:

| belt speed | commands against the plan | landing against the plan, on the encoder | landing against the plan, on the true travel |
|---|---|---|---|
| 1 m/s | 0.24 (0.06-0.59) | 0.26 (0.11-0.56) | 0.27 (0.11-0.56) |
| 2 m/s | 0.16 (0.11-0.26) | 0.28 (0.23-0.37) | 0.28 (0.23-0.37) |
| 3 m/s | 0.19 (0.18-0.19) | 0.35 (0.34-0.35) | 0.35 (0.34-0.35) |

- **The scheduler: a few millimetres.** *Commands against the plan* applies the
  planner's own model to every command at the time the valve driver stamped it: the
  clock alignment, the extrapolation of the encoder reading and the 1 ms tick, which
  alone can be 0.3 cm at 3 m/s. It was 0.06 to 0.26 cm in each run, apart from 0.59 cm
  in the run in which the guest stalled for 1.8 s.
- **The assumed valve adds a little:** its jitter (standard deviation 0.5 ms, an
  assumption) gives a p95 of 1.96 × 0.5 ms × speed, which is 0.1, 0.2 and 0.3 cm.
- **The encoder adds nothing visible:** it counts in 0.1 mm.
- The centres of the strips against the defects are not a timing measure here: defects
  in one band that lie closer together than 2 cm share one strip, whose centre lies
  between them (`experiments/summary_sorter/summary.md`).

### Scheduler faults (S4)

Mode `full`, belt at 2 m/s. The fault is armed a third of the way along the belt and
strikes when a jet is open.

| variant | runs | defects ejected | jet open past its window (ms) | closed by the driver | silence before the watchdog closed the jets (ms) | invariant violations |
|---|---|---|---|---|---|---|
| `kill` | 5 | 95.0 % (38 of 40 in every run) | 0 | at once, when the scheduler's connection closed: once per run | | 0 |
| `hang` (frozen for 300 ms) | 5 | 97.5 % (39 of 40 in every run) | 0 in four runs, 19 in one | by its watchdog: once per run | 20.0 to 27.8 | 0 |

- **`kill`:** the valve driver saw the scheduler's connection close and closed the open
  jets at once; no jet stayed open past its window. SLM restarted the scheduler, the
  bridge gave it the run again, and it ejected every defect that the camera reported
  from then on. Two defects stayed on the belt in all five runs: the one under the
  jets, whose window was lost with the old scheduler, and the next one, which the
  camera reported 64 to 75 ms after the kill, while SLM was restarting the scheduler.
- **`hang`:** the driver's watchdog closed the jets 20.0 to 27.8 ms after the
  scheduler's last message (design limit 30 ms: `watchdog_ms` 20 and its 10 ms check
  period). In four runs that was before the jet's window ended; in one the jet stayed
  open 19 ms past it. When the scheduler ran again its telemetry was 0.3 s old; it
  stayed in the telemetry failsafe until fresh samples arrived and then went on. The
  next defect, which the camera reported while the scheduler was frozen, reached the
  jets before the scheduler was back at work, and stayed on the belt in all five runs.

### Two runs with a stalled guest

The runner starts a run only when the host's CPUs are less than half busy
(*Reproduce the experiments*), but it cannot keep other work off the host during a
run. In two runs other work loaded the host, and the guest got almost no CPU time for
a moment:

- **S1-const1-s3.** 11.6 s into the run, for about 1.8 s, the scheduler's 1 ms executor
  ran 144 times, and the status messages that the guest sends ten times a second
  stopped and then arrived together. The belt simulator on the host kept sending: no
  gap of more than 40 ms between its messages. When the guest ran again, the
  scheduler's latest telemetry was 0.70 s old. It closed every jet, as it is built to
  (failsafe `TEL_STALE`, 706 ms in the run), and used them again once fresh telemetry
  arrived. Two of the 29 defects passed in that time, and no mode ejected them. These
  are `full`'s only misses in S1 to S3.
- **S1-const2-s1.** The same for 0.17 s, with 37 executor ticks; the telemetry was
  0.15 s old and the jets were closed for 77 ms. `full` still ejected all 40 defects.

Both runs passed every check of the test bed, so the rules kept them (*Reproduce the
experiments*): a run is set aside only when a check fails, never for what it
achieved. They count in the S1 means. They also show the safety rule at work: no jet
stayed open on stale telemetry.

## Reproduce the experiments

```sh
scripts/run_experiments.py --list
scripts/run_experiments.py --suite core      # E1-E3: speed profiles, three seeds each
scripts/run_experiments.py --suite faults    # E4-E10: load, flood, kills, calibration error
python -m spoton.report                      # tables and charts in experiments/summary/
scripts/run_experiments.py --scene sorter --suite all   # S1-S4, into experiments/summary_sorter/
```

Each suite writes its summary when it ends; `python -m spoton.report` writes it again
from the recorded runs. The sorter's experiments S1 to S4 are listed in
[`SORTER.md`](SORTER.md#experiments-and-targets); the suite switches the guest to the
sorter's configuration before its first run and back to the drone's after its last.

| id | condition |
|---|---|
| E1 | constant speed 3, 5, 7 m/s |
| E2 | speed step 7 to 3 and 3 to 7 m/s inside a lane |
| E3 | speed ramp 3 to 7 m/s |
| E4 | CPU load on the guest (`cpuhog`): executor above the load (design) and below it (ablation) |
| E5 | flood of detection messages: receiver with a sporadic budget (design) and plain FIFO above telemetry (ablation) |
| E6 | valve driver killed at a moment when two nozzles are open |
| E7 | detector killed: fallback `stop` and fallback `blanket` |
| E8 | scheduler killed (`kill`), and scheduler frozen for 300 ms (`hang`), at a moment when two nozzles are open |
| E9 | calibration error: true valve lag and drift differ from the configured values |
| E10 | telemetry cut for 300 ms; variant `over-weed`: the same cut at a moment when two nozzles are open (defined, not flown yet: no result in this document) |

In E10 `over-weed` the cut does not start at the instant the nozzles open: the guest reports
the opening over SSH and the host then sends the cut, so it starts about one SSH return
later. That delay has not been measured. At the first flight, compare the start of the cut
with the valve events in the run's logs and state the delay here.

The commands expect the Python environment of the README's *Host* section. A flight takes two to three
minutes with its preparation and evaluation: on our PC the 18 flights of the core suite
took about 44 minutes and the 36 of the fault suite about 83 minutes. A belt run takes
about a minute: the 31 runs of the sorter suite took 32 minutes, 13 of them spent
waiting for a quiet host (below).

- A run that already has `metrics.json` is skipped, so an interrupted suite can be
  started again and flies only what is missing.
- Before each run the runner waits until the host's CPUs are less than half busy,
  measured over 3 s from `/proc/stat` (`--max-busy 0.5`; `--max-busy 0` turns the wait
  off). The guest's virtual CPUs and the host's simulators share the host's cores with
  whatever else runs there. The load average cannot tell: the guest's virtual CPUs wake
  a thousand times a second and keep it near 7 on an idle host. The wait happens only
  before a run, so it makes interference less likely but cannot rule it out (*Two runs
  with a stalled guest* in the sorter's results). The drone's 54 flights were flown
  before the runner had it.
- A flight whose recording fails a check of the test bed (*Test bed clocks* in
  [`CLOCKS.md`](CLOCKS.md), *One ground-truth frame* below) is moved to `experiments/runs_discarded/`, listed in the
  summary, and flown again, at most twice. The rule looks only at the checks, never at
  what the flight achieved.
- A flight that ends without a result is reported as failed at the end of the suite.
  While we flew the 54 flights this happened once. In the first attempt at
  `E1-const5-s2` the PX4 simulator stopped advancing its time while the vehicle
  hovered after take-off.
  Without telemetry the scheduler went into its telemetry failsafe and kept every
  valve closed until the mission script gave up at its time limit. We did not find the
  cause inside PX4. The flight was flown again, and the first recording is not part of
  the results. None of the 31 belt runs failed or was set aside.

## Assumptions and limitations

- **Valve and spray model are assumptions.** Valve opening lag 60 ms, closing lag
  40 ms, jitter 5 ms, and the droplet drift constant 0.12 s are values we chose, not
  measurements of a real valve or nozzle (`config/spoton.yaml`, sections `planner` and
  `plant`). E9 shows how the result changes when these values are wrong. The lag is
  longer than that of published nozzle valves (sources in the README's *Assumptions*),
  which makes the timing harder, not easier.
- **Everything is simulated.** The vehicle is PX4 SIH, and the belt is our belt
  simulator. The valves are a shared memory object. No sprayer, belt or valve
  hardware was used.
- **The sorter scene has assumptions of its own,** from the air jets and the air
  pulse's flight to the belt drive, the encoder and the items:
  [`SORTER.md`](SORTER.md#assumptions), and its limits under
  [*Limits of this scene*](SORTER.md#limits-of-this-scene).
- **The camera is 2.5D.** It crops a generated top-down image of the field at the
  vehicle's position and heading. There is no lens model and no lighting change;
  motion blur is a box filter along the track (speed times a 2 ms exposure). The
  weeds are drawn so that a colour threshold detector finds them.
- **Ground truth.** The evaluator uses the simulator's true state
  (`HIL_STATE_QUATERNION`) to place the spray strips. The scheduler only sees the
  PX4 estimate.
- **One ground-truth frame.** The true state arrives as latitude and longitude. Two
  host processes turn it into local coordinates: perception, to render the camera
  frame at the true pose, and the recorder, for the evaluation. Both take the
  estimator's own origin for this (`GPS_GLOBAL_ORIGIN`, asked for until it arrives;
  `host/spoton/mavio.py`). At first each took the first `HOME_POSITION` it saw, and
  PX4's first home is a raw GPS fix from before the estimator has an origin: the two
  frames ended up as much as 4.4 cm apart, differently in every flight, so the camera
  showed the weeds a few centimetres away from where the evaluation looked for them.
  A check now measures this in every recording (`truth_frame` in `metrics.json`,
  limit 1.5 cm; `host/spoton/evaluator.py`), and a flight that fails it is set aside
  and flown again, like one that fails the clock check ([`CLOCKS.md`](CLOCKS.md)).
- **Swath overlap.** Lanes are 1.9 m apart under a boom that sprays 2.0 m, so
  neighbouring passes overlap by 10 cm. The position estimate wanders a few
  centimetres sideways between two passes, and without overlap a strip between them
  can stay dry. Weeds in the overlap are sprayed twice.
- **PX4 patches.** `third_party/px4/` holds three patches: a time stamp in the true
  state message, lower noise on the simulated GPS and IMU (to stand in for an RTK
  receiver and a vibration-isolated IMU), and even pacing of the simulator loop
  against the host's raw monotonic clock.
- **No wind.**
- **The blanket fallback does not know the field.** With the detector dead it opens
  every nozzle wherever the vehicle moves, also beyond the ends of the lanes (E7). The
  default fallback is `stop`.
- **A restarted scheduler has lost its plan.** Weeds that were reported before the
  restart and not yet sprayed are missed (E8), unless the camera still sees them
  afterwards and the detector reports them again.
- **No acceleration term.** `full` predicts the landing point from the current speed
  and takes that speed as constant while the valve opens and the droplets fall (0.18 s
  with the assumed valve). Where the vehicle accelerated from 3 to 7 m/s, this put the
  two edges we traced there 3 to 4 cm off.
- **Test bed clocks.** The virtual test bed keeps its clocks as two crystal
  oscillators would, and two checks guard that in every run: see
  [`CLOCKS.md`](CLOCKS.md), *Test bed clocks*.
- **The target is a virtual machine.** Its virtual CPUs are threads of the host, which
  can pause them for milliseconds. SpotOn's executor counts ticks that start late
  (`overruns`); on this test bed that counter also contains such pauses. It is
  reported as SpotOn's self-diagnostic, not as a property of the operating system.
