# The sorter scene: one core, two scenes

SpotOn's QNX side does one job: it opens and closes valves at positions given in
distance along a track, at the moment their effect lands there. A spot-spraying drone
is one place where that job comes up. The air-jet ejector of a conveyor sorter is
another: a camera sees a defect on the belt, and a valve some distance further on must
blow it off the belt as it passes.

The sorter scene runs **the same QNX binaries** (`bridge`, `spraysched`, `boom`) as the
drone scene. Only their configuration file differs. Everything that changes lives on
the host: a belt simulator stands in for PX4, and a belt with items stands in for the
field.

```
scripts/qnx_scene.sh sorter          # the guest takes config/sorter.yaml (restarts its processes)
scripts/run_demo.sh --config config/sorter.yaml --profile const2
scripts/run_experiments.py --scene sorter --suite all       # S1-S4 below
scripts/qnx_scene.sh drone           # back to the drone scene
```

`scripts/run_demo.sh` refuses to start a run on the guest when the guest's
`spoton.conf` is not the one this scene's configuration generates
(`runner.check_guest_conf`, via `scripts/qnx_ctl.sh conf`).

## How the drone maps onto the belt

The ejector bar is fixed and the belt moves. In the belt's own frame the items lie still
and the bar travels along the belt. A belt pass therefore looks to the QNX side like one
lane of a field: north is the distance along the belt, east the position across it, and
the "vehicle" always heads north (yaw 0).

| | drone scene | sorter scene |
|---|---|---|
| Configuration | `config/spoton.yaml` | `config/sorter.yaml` (extends the drone file; the sections it names replace the drone's whole) |
| Motion source | PX4 v1.18 SIH quadrotor | `host/spoton/beltsim.py`, on PX4's ports with PX4's MAVLink messages |
| Position the scheduler plans with | PX4's EKF estimate (`LOCAL_POSITION_NED`) | the belt encoder: counts of 0.1 mm, speed over the last 10 ms (`LOCAL_POSITION_NED`) |
| Ground truth for the evaluation | `HIL_STATE_QUATERNION` (latitude and longitude) | `ODOMETRY`, estimator type MOCAP: the belt's exact travel. `HIL_STATE_QUATERNION` carries 1e-7 degree steps, about 1 cm, too coarse for items a few centimetres across |
| Targets / others | weeds / crops | green defects / orange good items (`host/spoton/belt_field.py`) |
| Valves | 4 nozzles, 0.5 m apart, 0.5 m bands | 8 air jets, 0.10 m apart, 0.10 m bands, over a 0.8 m belt |
| Speed | 3-7 m/s | 1-3 m/s |
| Valve lag (open / close) | 60 / 40 ms | 4 / 3 ms (valve and driver) |
| Delay from valve to target ("drift") | 0.12 s of droplet flight | 1 ms of air-pulse flight |
| Camera | 60 fps, 4.0 m footprint along the track, 7 m ahead of the boom | 60 fps, 0.375 m along the belt, centre 0.4 m before the ejector line |
| Dead-man watchdog of the valve driver | 50 ms | 20 ms |

The belt simulator samples the belt on whole milliseconds of the host's
`CLOCK_MONOTONIC_RAW` and stamps `TIMESYNC` as it leaves, as the patched PX4 SIH does,
so the bridge's clock alignment and the evaluator's clock checks work unchanged. Its
speed profiles are constant, a step, a ramp, and a stop: the belt brakes to a standstill
at 40 % of its length, stands for 2 s and restarts. Belt acceleration is limited to
2 m/s²; the belt reaches its first speed before the camera can see the first item.

The planner treats a belt like any track. Below `v_min` (0.2 m/s) it ejects nothing:
detections are not planned, windows waiting ahead stay pending, and a window that is
open when the belt drops below `v_min` is closed (cause `SLOW`) and finished. A defect
under the bar at the moment the belt stops is therefore only partly ejected.
`tests/test_plan.c`, case 10, fixes this behaviour, together with the pending window
that is ejected correctly after the restart and the time mode, which fires by the clock
and misses it.

## Assumptions

Every physical value of the scene is an assumption of the simulation, not a measurement
(`config/sorter.yaml`, sections `belt`, `planner`, `plant`):

- Valve and driver lag 4 ms to open and 3 ms to close, with a random jitter of 0.5 ms
  (standard deviation). The air pulse reaches the item 1 ms after the valve opens.
- Belt drive acceleration 2 m/s². Encoder resolution 0.1 mm; the belt speed is taken
  over 10 ms of counts.
- Items are discs of 2.5-4.5 cm radius lying in one layer at least 1 cm apart: 15 good
  items and 2.5 defects per square metre of belt. They do not roll or slip.
- Ejection is a two-dimensional coverage model. A defect counts as ejected when 90 % of
  its area passes under an open jet, and a good item counts as hit (lost) when 10 % of
  its area does. Particle flight and the air jet's shape are not modelled.

Published figures to compare them with (read in the documents on 2026-12-08):

- Ejector valve: the MATRIX 820 series, a 2/2 valve for this kind of work, switches
  open in under 5 ms and closed in under 2 ms at 24 V, and in under 1 ms with the
  maker's "Speed-Up" drive; the times vary with the working pressure (manufacturer's
  brochure, copy by distributor Bibus:
  <https://www.bibus.nl/media/wysiwyg/Ventielen/Matrix_brochure.pdf>). The scene's 4 / 3 ms
  stand for such a valve on a plain 24 V driver.
- Belt speed: the laboratory belt sorter of Pieper et al., "Numerical modeling of an
  automated optical belt sorter using the Discrete Element Method", runs at a constant
  1.5 m/s (authors' copy: <https://isas.iar.kit.edu/pdf/PowTec16_Pieper.pdf>). In
  Recycling Product News (10 August 2020), TOMRA's Atienza puts the belt of most optical
  sorters "at around 2.8 m/second, or maybe up to 3.2 m/second"
  (<https://www.recyclingproductnews.com/article/34541/6msecond-sorting-of-fiber-and-plastics-with-tomra-autosort-speedair>).
- The air pulse's flight from the nozzle to the item: no published measurement was
  found. Its 1 ms stays an assumption.

## Experiments and targets

The targets below were written on 2026-12-08, before the sorter's runs on the QNX guest.
Runs against the host reference scheduler (`--target refsched`) had been made to
develop the belt simulator and the scripts; they are development data and are not
reported.

| Experiment | What it does | Runs |
|---|---|---|
| S1 | constant belt speed 1, 2 and 3 m/s | 3 belts each |
| S2 | speed step 3 -> 1 m/s and 1 -> 3 m/s at half the belt; ramp 1 -> 3 m/s | 3 belts each |
| S3 | the belt stops at 40 % of its length for 2 s and restarts (2 m/s) | 3 belts |
| S4 kill | `spraysched` killed a third of the way along the belt, when a jet is open (2 m/s) | 5 |
| S4 hang | `spraysched` frozen for 300 ms, likewise | 5 |

All three trigger modes run side by side in every run, as in the drone scene: `full`
(SpotOn), `distance` (fixed lead for the nominal speed 2 m/s) and `time` (fire times set
at detection).

Targets for mode `full`, judged on the mean over the runs of each row:

1. S1: ejects at least 95 % of the defects at every belt speed.
2. S1: jet edge error p95 at most 1 cm at every belt speed (a fifth of the smallest
   defect's diameter).
3. S2: ejects at least 90 % of the defects while the belt speed changes.
4. S3: ejects at least 90 % of the defects when the belt stops and restarts.
5. S4 kill: no jet open outside the plan when the scheduler dies.
6. S4 hang: the valve driver closes the jets within `watchdog_ms` + 10 ms (30 ms) of the
   frozen scheduler's last message.
7. All runs: no jet open while the telemetry is stale (safety invariant).

Good items hit are reported without a target. A jet is 10 cm wide and opens over the
whole width of every band a defect touches, so good items next to a defect are hit even
when the timing is exact; that number says more about the jet pitch than about timing.

The detector runs on the host and belongs to the test bed. A defect it does not report
counts as not ejected in every mode; the summary names the runs in which that happened.

The results are in `experiments/summary_sorter/summary.md`
(`PYTHONPATH=host python -m spoton.report --runs-dir experiments/runs_sorter --out
experiments/summary_sorter`). Failed targets are reported as failed.

## Limits of this scene

- **MAVLink in front of a belt.** The belt simulator speaks MAVLink only because the
  QNX bridge parses MAVLink. A real sorter would read its encoder directly, for example
  through a counter behind a QNX resource manager, and would not need the bridge's clock
  alignment.
- **Eight jets.** `PLAN_MAX_NOZZLES`, `BOOM_MAX_NOZZLES` and the 8-bit output masks of
  the protocol allow eight valves per bank. Industrial sorters have dozens to hundreds
  of jets; more would need wider masks in `plan.h`, `boom_api.h` and `spoton_proto.h`.
- **Coverage, not flight.** The evaluation asks whether a jet was open over a defect,
  not whether the defect would have left the belt.
- **Simulation only.** No sorter hardware was used. Belt, encoder, camera, valves and
  items are simulated on the host; the scheduler, valve driver and bridge run on QNX 8.0
  in a QEMU/KVM virtual machine.
