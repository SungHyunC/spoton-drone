# PX4 patches

`scripts/px4_build.sh` checks out PX4-Autopilot `v1.18.0` and applies these three
patches before it builds the SIH quadrotor:

| patch | what it changes |
|---|---|
| `hil_state_time_usec.patch` | backport of one line from PX4 main: fills `HIL_STATE_QUATERNION.time_usec` (left at 0 in v1.18.0), so the ground-truth stream carries the autopilot's clock |
| `sih_realtime_pacing.patch` | keeps the SIH simulated clock in step with real time (simulation pacing only) |
| `sih_rtk_grade_sensors.patch` | lowers the simulated GNSS and IMU noise to stand in for RTK positioning and a vibration-isolated IMU (an assumption of the test bed, stated in the README) |

Vehicle dynamics, estimator and flight controllers are stock PX4.

Each patch starts with a plain-text description of why it is needed.

## Licence

The patches modify files of [PX4-Autopilot](https://github.com/PX4/PX4-Autopilot),
which is licensed under the BSD 3-Clause licence, copyright (c) PX4 Development
Team. The changed PX4 code stays under that licence; see `LICENSE` in the PX4
repository. The rest of this repository is MIT licensed.

PX4 itself is not included here: it is fetched from its own repository at build time.
