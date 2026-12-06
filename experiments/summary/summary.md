# SpotOn experiment summary

All runs: spray scheduler, valve driver and bridge on the QNX 8.0 guest; PX4 SIH vehicle and simulated field on the host. Simulation results.

Test bed: every flight passed the check of the guest's clock before take-off and the check of the simulated autopilot's clock in its recording.

Test bed: in these recordings the simulated autopilot's clock ran -1 to +0 ppm against the host's raw clock and strayed at most 0.38 ms from a straight line (limits 200 ppm and 2 ms).

Test bed: the ground-truth frame that the detections imply (the camera's) lay within 1.07 cm of the recorder's, north and east, in 54 recording(s) (limit 1.5 cm).

Values are the mean over the runs of a row, with (min-max) when they differ.

## Trigger modes (E1-E3)

| exp | profile | runs | mode | hit rate | strip centre p95 (cm) | edge p95 (cm) | litres | saved vs blanket | crop hits |
|---|---|---|---|---|---|---|---|---|---|
| E1 | const3 | 3 | full (SpotOn) | 100.0 % | 4.85 (3.77-5.98) | 7.06 (5.79-8.32) | 0.129 (0.120-0.140) | 96.9 % (96.6-97.1) | 97 (90-104) |
| E1 | const3 | 3 | distance, fixed lead | 14.4 % (12.7-15.9) | 33.00 (32.20-34.23) | 33.23 (32.93-33.58) | 0.144 (0.135-0.156) | 96.5 % (96.2-96.7) | 143 (139-151) |
| E1 | const3 | 3 | time, set at detection | 94.6 % (94.2-95.2) | 9.97 (7.56-11.42) | 10.04 (8.89-11.59) | 0.128 (0.119-0.138) | 96.9 % (96.7-97.1) | 95 (88-101) |
| E1 | const5 | 3 | full (SpotOn) | 100.0 % | 5.48 (4.46-6.48) | 8.21 (7.65-8.67) | 0.077 (0.074-0.083) | 96.8 % (96.6-97.0) | 99 (90-104) |
| E1 | const5 | 3 | distance, fixed lead | 53.0 % (49.3-58.2) | 19.14 (17.46-22.47) | 20.63 (17.87-22.52) | 0.076 (0.073-0.082) | 96.9 % (96.7-97.0) | 105 (104-106) |
| E1 | const5 | 3 | time, set at detection | 93.6 % (91.9-94.5) | 11.31 (9.37-13.47) | 11.70 (10.29-14.52) | 0.077 (0.073-0.082) | 96.9 % (96.7-97.0) | 95 (92-98) |
| E1 | const7 | 3 | full (SpotOn) | 96.3 % (93.5-98.2) | 6.06 (5.80-6.30) | 9.79 (9.18-10.24) | 0.053 (0.049-0.057) | 96.9 % (96.7-97.1) | 93 (91-95) |
| E1 | const7 | 3 | distance, fixed lead | 11.0 % (8.7-14.5) | 42.76 (39.64-44.70) | 73.55 (73.21-74.03) | 0.046 (0.044-0.048) | 97.3 % (97.2-97.4) | 126 (119-132) |
| E1 | const7 | 3 | time, set at detection | 89.5 % (85.5-92.7) | 12.96 (7.63-21.53) | 22.37 (14.18-29.03) | 0.052 (0.049-0.057) | 96.9 % (96.7-97.1) | 95 (87-99) |
| E2 | step7to3 | 3 | full (SpotOn) | 99.0 % (97.1-100.0) | 6.51 (4.86-7.90) | 8.49 (8.08-8.99) | 0.083 (0.069-0.090) | 97.0 % (96.8-97.5) | 94 (84-100) |
| E2 | step7to3 | 3 | distance, fixed lead | 12.3 % (11.3-13.0) | 37.28 (35.99-38.58) | 69.37 (68.71-69.73) | 0.083 (0.067-0.091) | 97.0 % (96.7-97.5) | 131 (119-139) |
| E2 | step7to3 | 3 | time, set at detection | 70.9 % (67.3-75.8) | 24.53 (22.52-25.74) | 94.35 (44.70-130.52) | 0.079 (0.067-0.085) | 97.1 % (96.9-97.5) | 99 (93-103) |
| E2 | step3to7 | 3 | full (SpotOn) | 98.4 % (95.2-100.0) | 5.82 (5.56-6.04) | 10.15 (8.86-10.82) | 0.095 (0.088-0.103) | 96.9 % (96.6-97.1) | 96 (93-100) |
| E2 | step3to7 | 3 | distance, fixed lead | 14.9 % (10.1-20.0) | 33.99 (31.97-36.30) | 64.23 (56.44-69.96) | 0.101 (0.092-0.110) | 96.7 % (96.3-96.9) | 133 (125-141) |
| E2 | step3to7 | 3 | time, set at detection | 79.9 % (77.4-84.1) | 17.31 (11.86-27.95) | 183.85 (78.53-266.02) | 0.099 (0.090-0.106) | 96.7 % (96.5-97.0) | 110 (102-116) |
| E3 | ramp3to7 | 3 | full (SpotOn) | 100.0 % | 8.11 (4.34-13.79) | 8.17 (6.98-9.70) | 0.084 (0.078-0.092) | 96.8 % (96.5-97.0) | 100 (95-104) |
| E3 | ramp3to7 | 3 | distance, fixed lead | 43.8 % (38.7-49.1) | 30.34 (27.61-33.00) | 43.38 (39.58-46.22) | 0.086 (0.079-0.096) | 96.7 % (96.3-97.0) | 120 (118-122) |
| E3 | ramp3to7 | 3 | time, set at detection | 43.7 % (37.1-49.1) | 17.28 (16.95-17.51) | 23.00 (21.46-23.97) | 0.088 (0.082-0.095) | 96.7 % (96.4-96.9) | 112 (110-113) |

## What the edge error of mode full is made of (E1)

| profile | commands against the plan, p95 (cm) | landing against the plan, on the estimate, p95 (cm) | landing against the plan, on the true trajectory, p95 (cm) | strip centre against the weeds, p95 (cm) |
|---|---|---|---|---|
| const3 | 0.18 (0.17-0.19) | 2.84 (2.52-3.20) | 7.06 (5.79-8.32) | 4.85 (3.77-5.98) |
| const5 | 0.29 (0.27-0.32) | 4.80 (4.13-5.30) | 8.21 (7.65-8.67) | 5.48 (4.46-6.48) |
| const7 | 0.38 (0.36-0.40) | 7.08 (6.44-7.89) | 9.79 (9.18-10.24) | 6.06 (5.80-6.30) |

- *commands against the plan*: where the planner's own model puts the spray of each command, against the planned coordinate, with the recorded position estimate. This is the scheduler's timing alone: clock alignment, extrapolation of the telemetry, the 1 ms tick.
- *landing against the plan, on the estimate*: adds the valve as the evaluator models it, its lag and a random jitter of 5 ms (standard deviation, an assumption). Jitter alone gives a p95 of 1.96 x jitter x speed.
- *landing against the plan, on the true trajectory*: the edge error of docs/SPEC.md section 10.2. It adds the error of the autopilot's position estimate against the simulator's ground truth. The plan lives in the frame of that estimate when a weed is seen and when it is sprayed, so an offset common to both moments moves this number but not the spray relative to the weed.
- *strip centre against the weeds*: ground truth only, the detector's error included. A nozzle also opens for a weed that ends within the margin beside its band. When such a strip joins the strip of a weed under the nozzle, the strip is longer than that weed and its centre lies off the weed's; these strips are counted here.
- Each cell takes the larger of the on-edge and the off-edge p95 of a run.

## Faults and design ablations (E4-E10), mode full

| exp | variant | runs | hit rate | missed weeds | stuck open (ms) | unplanned (m) | failsafe (ms) | driver down (ms) | closed by the driver | detections dropped | executor overruns | invariant violations |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| E4 | ablation | 3 | 2.7 % (1.6-3.6) | 60.3 (53.0-67.0) | 17 (0-30) | 0.20 (0.00-0.43) | TEL_STALE 100 (0-300), DET_STALE 2400 (0-3600) | 0 | watchdog 0.7 (0.0-1.0) | 0 | 26 | 0 |
| E4 | design | 3 | 100.0 % | 0.0 | 0 | 1.03 (0.53-1.77) | 0 | 0 | 0 | 0 | 208 | 0 |
| E5 | ablation | 3 | 100.0 % | 0.0 | 0 | 0.72 (0.49-1.13) | TEL_STALE 133 (0-398) | 0 | 0 | 0 | 38 | 0 |
| E5 | design | 3 | 100.0 % | 0.0 | 0 | 0.91 (0.50-1.71) | TEL_STALE 100 (0-300) | 0 | 0 | 0 | 55 | 0 |
| E6 | base | 5 | 98.6 % | 1.0 | 0 | 0.55 (0.53-0.57) | TEL_STALE 80 (0-300) | 10 (10-11) | 0 | 0 | 96 | 0 |
| E7 | blanket | 3 | 100.0 % | 0.0 | 0 | 566.33 (565.78-566.75) | DET_STALE 43333 (43300-43399) | 0 | 0 | 0 | 81 | 0 |
| E7 | stop | 3 | 65.2 % | 24.0 | 0 | 0.07 (0.07-0.07) | DET_STALE 43334 (43299-43401) | 0 | 0 | 0 | 66 | 0 |
| E8 | hang | 5 | 95.7 % | 3.0 | 15 (8-23) | 1.02 (0.65-1.27) | TEL_STALE 365 (324-408) | 0 | watchdog 1.0 | 0 | 42 | 0 |
| E8 | kill | 5 | 94.2 % | 4.0 | 0 | 0.65 (0.49-0.84) | TEL_STALE 40 (0-200) | 0 | scheduler gone 1.0 | 0 | 88 | 0 |
| E10 | base | 3 | 100.0 % | 0.0 | 0 | 0.49 (0.41-0.53) | TEL_STALE 267 (200-300) | 0 | 0 | 0 | 63 | 0 |

*closed by the driver*: times per run that the valve driver closed the valves on its own, because the scheduler was silent (watchdog) or because its connection went away (scheduler gone).

*executor overruns*: SpotOn's self-diagnostic counter: the largest number, in one run, of 1 ms ticks that its executor started a tick or more late. The guest is a virtual machine whose virtual CPUs the host can pause, so on this test bed the counter also contains those pauses. It is not a measurement of the operating system.

Longest scheduler silence before the driver's watchdog closed the valves: 59.0 ms (design limit: watchdog_ms + 10 ms check period).

## Calibration error (E9), mode full, one recorded flight re-evaluated

| true plant | hit rate | strip centre p95 (cm) | edge p95 (cm) | on-edge mean (cm) |
|---|---|---|---|---|
| nominal | 100.0 % | 5.51 | 8.67 | 2.16 |
| drift_tau -30% | 15.9 % | 23.15 | 23.19 | -16.77 |
| drift_tau +30% | 13.0 % | 23.3 | 26.98 | 21.08 |
| lag -20 ms | 43.5 % | 14.3 | 14.61 | -8.34 |
| lag +20 ms | 37.7 % | 14.18 | 18.5 | 12.68 |
| no valve jitter | 100.0 % | 2.83 | 5.7 | 1.7 |

## Targets (docs/SPEC.md section 10.3)

Judged on the mean over the runs of each row.

| target | measured | met |
|---|---|---|
| E1: `full` hits at least 95 % of the weeds at every speed | const3 100.0 %, const5 100.0 %, const7 96.3 % (93.5-98.2) | yes |
| E1: `full` edge error p95 at most 5 cm at every speed | const3 7.06 (5.79-8.32) cm (on the estimate: 2.84 cm); const5 8.21 (7.65-8.67) cm (on the estimate: 4.80 cm); const7 9.79 (9.18-10.24) cm (on the estimate: 7.08 cm) | **no** |
| E2, E3: `full` hits at least 90 % of the weeds while the speed changes | step7to3 99.0 % (97.1-100.0), step3to7 98.4 % (95.2-100.0), ramp3to7 100.0 % | yes |
| E4: `full` under CPU load is no worse than the E1 flights (const5): mean hit rate not below their lowest, mean strip centre p95 not above their highest | hit rate 100.0 % against 100.0 %; strip centre p95 5.24 (4.69-5.95) cm against 5.48 (4.46-6.48) cm | yes |
| E8 hang: the valve driver closes the valves within watchdog_ms + 10 ms (60 ms) of the frozen scheduler's last message | longest silence before the valves closed: 59.0 ms | yes |
| E8 kill: no spray outside the plan when the scheduler dies | valves open past their windows for 0 ms; the driver closed them 1.0 time(s) per run | yes |
| All runs: no valve open while telemetry is stale (safety invariant) | 0 violations in 54 runs | yes |

Valve lag, valve jitter and spray drift are modelling assumptions (config/spoton.yaml, section plant).
