# SpotOn sorter experiment summary

All runs: the scheduler, valve driver and bridge of the drone scene, the same binaries, on the QNX 8.0 guest with the sorter's configuration (config/sorter.yaml); belt simulator, camera and items on the host. Simulation results.

Test bed: every run passed the check of the guest's clock before it started and the check of the belt simulator's simulated clock in its recording.

Test bed: in these recordings the belt simulator's clock ran -3 to +3 ppm against the host's raw clock and strayed at most 0.19 ms from a straight line (limits 200 ppm and 2 ms).

Test bed: the ground-truth frame that the detections imply (the camera's) lay within 0.05 cm of the recorder's, north and east, in 31 recording(s) (limit 1.5 cm).

Values are the mean over the runs of a row, with (min-max) when they differ.

## Belt speed (S1-S3)

| exp | profile | runs | mode | defects ejected | jet centre p95 (cm) | edge p95 (cm) | jets open (s) | good items hit |
|---|---|---|---|---|---|---|---|---|
| S1 | const1 | 3 | full (SpotOn) | 97.7 % (93.1-100.0) | 1.90 (0.08-5.52) | 0.27 (0.11-0.56) | 5.01 (3.79-6.26) | 2.5 % (1.3-4.4) |
| S1 | const1 | 3 | distance, fixed lead | 97.7 % (93.1-100.0) | 2.28 (0.59-5.59) | 0.97 (0.56-1.67) | 5.15 (3.99-6.42) | 2.5 % (1.3-4.4) |
| S1 | const1 | 3 | time, set at detection | 97.7 % (93.1-100.0) | 1.88 (0.13-5.34) | 0.51 (0.16-1.18) | 5.01 (3.77-6.26) | 2.5 % (1.3-4.4) |
| S1 | const2 | 3 | full (SpotOn) | 100.0 % | 2.00 (0.17-5.43) | 0.28 (0.23-0.37) | 2.54 (2.02-3.12) | 2.4 % (1.3-4.4) |
| S1 | const2 | 3 | distance, fixed lead | 78.2 % (72.5-82.9) | 3.32 (1.98-4.95) | 2.32 (2.05-2.68) | 2.59 (2.02-3.20) | 2.5 % (1.3-3.6) |
| S1 | const2 | 3 | time, set at detection | 100.0 % | 2.08 (0.26-5.44) | 0.38 (0.31-0.49) | 2.55 (2.03-3.13) | 2.4 % (1.3-4.4) |
| S1 | const3 | 3 | full (SpotOn) | 100.0 % | 1.98 (0.24-5.44) | 0.35 (0.34-0.35) | 1.70 (1.35-2.09) | 2.4 % (1.3-4.4) |
| S1 | const3 | 3 | distance, fixed lead | 34.5 % (31.0-40.0) | 3.34 (3.20-3.47) | 3.63 (3.58-3.69) | 1.69 (1.36-2.10) | 2.5 % (1.3-3.6) |
| S1 | const3 | 3 | time, set at detection | 100.0 % | 2.07 (0.41-5.37) | 0.53 (0.52-0.54) | 1.70 (1.35-2.09) | 2.4 % (1.3-4.4) |
| S2 | step3to1 | 3 | full (SpotOn) | 100.0 % | 2.00 (0.22-5.52) | 0.39 (0.31-0.50) | 3.11 (2.69-3.83) | 2.4 % (1.3-4.4) |
| S2 | step3to1 | 3 | distance, fixed lead | 68.8 % (57.1-79.3) | 3.21 (3.11-3.32) | 3.57 (3.45-3.72) | 3.13 (2.76-3.82) | 2.3 % (1.8-3.2) |
| S2 | step3to1 | 3 | time, set at detection | 90.9 % (86.2-95.0) | 6.77 (5.63-8.12) | 3.67 (1.35-5.69) | 3.03 (2.60-3.75) | 2.5 % (1.3-4.4) |
| S2 | step1to3 | 3 | full (SpotOn) | 100.0 % | 2.48 (0.84-5.52) | 0.55 (0.29-0.91) | 3.54 (2.54-4.38) | 2.4 % (1.3-4.4) |
| S2 | step1to3 | 3 | distance, fixed lead | 68.7 % (65.5-75.0) | 4.62 (2.86-5.52) | 4.09 (3.40-5.35) | 3.52 (2.54-4.39) | 2.7 % (1.3-4.8) |
| S2 | step1to3 | 3 | time, set at detection | 90.4 % (89.7-91.4) | 6.71 (6.22-7.48) | 6.80 (5.71-7.91) | 3.65 (2.58-4.51) | 2.4 % (1.3-4.4) |
| S2 | ramp1to3 | 3 | full (SpotOn) | 100.0 % | 1.94 (0.13-5.47) | 0.27 (0.24-0.31) | 2.83 (2.04-3.61) | 2.4 % (1.3-4.4) |
| S2 | ramp1to3 | 3 | distance, fixed lead | 77.3 % (72.5-80.0) | 3.69 (2.71-5.23) | 2.78 (2.62-3.08) | 2.84 (2.05-3.62) | 2.4 % (1.3-4.4) |
| S2 | ramp1to3 | 3 | time, set at detection | 98.1 % (94.3-100.0) | 2.93 (1.72-5.16) | 1.74 (1.56-1.84) | 2.92 (2.11-3.73) | 2.7 % (1.3-4.8) |
| S3 | stop2 | 3 | full (SpotOn) | 100.0 % | 1.97 (0.15-5.54) | 0.24 (0.20-0.26) | 2.75 (2.08-3.37) | 2.4 % (1.3-4.4) |
| S3 | stop2 | 3 | distance, fixed lead | 86.1 % (79.3-91.4) | 2.08 (1.99-2.14) | 2.20 (2.15-2.24) | 2.87 (2.18-3.52) | 2.3 % (1.3-3.6) |
| S3 | stop2 | 3 | time, set at detection | 88.6 % (82.9-93.1) | 7.02 (5.63-9.05) | 9.29 (5.24-15.68) | 2.67 (2.20-3.19) | 2.7 % (1.3-4.4) |

*defects ejected*: of all defects on the belt. The host's detector reported every defect in every run.

*jet centre p95*: the centre of each open jet's strip against the defects under it. Defects in one band that lie closer together than 2 cm share one strip, whose centre lies between them, so this value does not measure timing; the edge error does.

*good items hit*: good items with at least 10 % of their area under an open jet, of all good items on the belt (the sorter would lose them). A jet is 10 cm wide and opens over the whole width of every band a defect touches, so good items beside a defect are hit even when the timing is exact.

*jets open*: the time the jets of one bank were open in one run, summed over the jets (air use is not modelled).

## What the edge error of mode full is made of (S1)

| profile | commands against the plan, p95 (cm) | landing against the plan, on the estimate, p95 (cm) | landing against the plan, on the true trajectory, p95 (cm) | strip centre against the defects, p95 (cm) |
|---|---|---|---|---|
| const1 | 0.24 (0.06-0.59) | 0.26 (0.11-0.56) | 0.27 (0.11-0.56) | 1.90 (0.08-5.52) |
| const2 | 0.16 (0.11-0.26) | 0.28 (0.23-0.37) | 0.28 (0.23-0.37) | 2.00 (0.17-5.43) |
| const3 | 0.19 (0.18-0.19) | 0.35 (0.34-0.35) | 0.35 (0.34-0.35) | 1.98 (0.24-5.44) |

- *commands against the plan*: where the planner's own model puts the air pulse of each command, against the planned coordinate, with the recorded belt encoder reading. This is the scheduler's timing alone: clock alignment, extrapolation of the encoder reading, the 1 ms tick.
- *landing against the plan, on the estimate*: adds the valve as the evaluator models it, its lag and a random jitter of 0.5 ms (standard deviation, an assumption). Jitter alone gives a p95 of 1.96 x jitter x speed.
- *landing against the plan, on the true trajectory*: adds the encoder's error against the belt's exact travel (counts of 0.1 mm, speed over 10 ms).
- *strip centre against the defects*: ground truth only, the detector's error included. A jet opens for every defect in its band, and defects in one band that lie closer together than the planner merges (2 cm) share one strip, whose centre lies between them. Such strips are counted here, so this value does not measure timing.
- Each cell takes the larger of the on-edge and the off-edge p95 of a run.

## Scheduler faults (S4), mode full

| exp | variant | runs | defects ejected | missed defects | jet open past its window (ms) | failsafe (ms) | closed by the driver | executor overruns | invariant violations |
|---|---|---|---|---|---|---|---|---|---|
| S4 | hang | 5 | 97.5 % | 1.0 | 4 (0-19) | TEL_STALE 370 (322-424) | watchdog 1.0 | 1240 | 0 |
| S4 | kill | 5 | 95.0 % | 2.0 | 0 | TEL_STALE 40 (0-199) | scheduler gone 1.0 | 362 | 0 |

*closed by the driver*: times per run that the valve driver closed the jets on its own, because the scheduler was silent (watchdog) or because its connection went away (scheduler gone). A closed jet ejects nothing: the defects it would have removed stay on the belt.

*executor overruns*: the largest number, in one run, of 1 ms ticks that the executor started a tick or more late; on this test bed that includes pauses of the virtual machine. It is not a measurement of the operating system.

Longest scheduler silence before the driver's watchdog closed the jets: 27.8 ms (design limit: watchdog_ms + 10 ms check period).

## Targets (docs/SORTER.md, set before the runs)

Judged on the mean over the runs of each row.

| target | measured | met |
|---|---|---|
| S1: `full` ejects at least 95 % of the defects at every belt speed | const1 97.7 % (93.1-100.0), const2 100.0 %, const3 100.0 % | yes |
| S1: `full` jet edge error p95 at most 1 cm at every belt speed | const1 0.27 (0.11-0.56) cm; const2 0.28 (0.23-0.37) cm; const3 0.35 (0.34-0.35) cm | yes |
| S2: `full` ejects at least 90 % of the defects while the belt speed changes | step3to1 100.0 %, step1to3 100.0 %, ramp1to3 100.0 % | yes |
| S3: `full` ejects at least 90 % of the defects when the belt stops and restarts | stop2 100.0 % | yes |
| S4 hang: the valve driver closes the jets within watchdog_ms + 10 ms (30 ms) of the frozen scheduler's last message | longest silence before the jets closed: 27.8 ms | yes |
| S4 kill: no jet outside the plan when the scheduler dies | jets open past their windows for 0 ms; the driver closed them 1.0 time(s) per run | yes |
| All runs: no jet open while telemetry is stale (safety invariant) | 0 violations in 31 runs | yes |

Valve lag and jitter, the air pulse's flight, the belt drive and the encoder are modelling assumptions (config/sorter.yaml, sections planner, plant, belt).
