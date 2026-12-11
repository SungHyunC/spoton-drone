# SpotOn: distance-domain actuation on QNX — spot spraying drone and conveyor sorter

**A camera sees a target; a valve further along the track must act as the target
passes. SpotOn's scheduler on QNX 8.0 opens each valve at the moment its effect lands
on a target given as a distance along the track, at whatever speed the track moves.
One QNX core, two scenes: a spray drone that sprays only the weeds, and a conveyor
sorter whose air jets blow defects off a belt.**

Entry for the QNX Global Hackathon 2026, category *Robotics & Medical*. Built for the
hackathon: every commit dates from 2026-12-05 or later. Everything is simulated, and
the valve and spray models are assumptions (*Assumptions* below).

**Demo video (2:57):** https://youtu.be/98Hl1IZbfvo (source: [`video/`](video/README.md))

![One stretch of a recorded flight: the vehicle passes and three trigger modes spray](docs/media/sprayanim.gif)

*12 m of a recorded drone flight on the QNX guest, half speed, one strip per trigger
mode. The vehicle has just braked from 7 to 3 m/s. `full` (SpotOn) hits all 7 weeds;
`distance`, whose lead is right at 5 m/s, sprays about 30 cm early; `time`, a timer set
when the camera saw the weed, sprays about 10 cm late. (`python -m spoton.sprayanim`)*

## What it does

At 7 m/s a valve that opens 10 ms late puts the spray 7 cm past the weed, and "open
the valve N ms after the camera saw the target" is right at one speed only.
SpotOn plans in distance: each detection becomes a window along the track, and every
1 ms the scheduler predicts where an opening valve's effect would land, from the valve
lag, the time the spray or air pulse takes to arrive, and the current speed. Two
baselines run in the same runs on their own valve banks, with the same detections:
`distance` (a fixed lead, tuned for one speed) and `time` (a timer set at detection).

| | drone scene | sorter scene ([`docs/SORTER.md`](docs/SORTER.md)) |
|---|---|---|
| track, speed | three lanes over a field, 3 to 7 m/s | a conveyor belt, 1 to 3 m/s |
| targets | weeds among crop plants | defects among good items |
| valves | 4 spray nozzles, lag 60 / 40 ms | 8 air jets, lag 4 / 3 ms |
| motion source | PX4 SIH quadrotor | belt simulator with an encoder, on PX4's ports |

The QNX side, `bridge`, `spraysched` and `boom`, is the same binaries in both scenes;
only its configuration file differs. Field, camera and detector run on the host.

## Why QNX

Not speed claims: properties of the design that QNX's architecture gives us.

- **A valve cannot outlive its controller.** The valve driver is a resource manager,
  and the scheduler drives the valves through an open file. However the scheduler
  dies, the kernel closes that file, and the driver's close handler shuts every valve
  at once, with no timeout. A watchdog pulse in the driver's own loop covers a
  scheduler that is alive but silent.
- **Priorities decide.** The 1 ms executor is a FIFO thread at priority 60, above the
  network stack (21); lower-priority work cannot preempt it. The scheduler serves each
  message at its sender's priority.
- **Only what died restarts.** SLM restarts the process that died, and only that one.
  The valve state lives in shared memory, so a restarted driver closes the valves its
  predecessor left open.
- **Least privilege.** The three processes drop root after taking the abilities they
  need, and only group `spray` may drive a valve.

The [codelab](codelab/README.md) builds the first of these from scratch in one file.

## QNX evidence

| QNX feature | open this file: function | in the video |
|---|---|---|
| Resource manager (`resmgr_attach`, `iofunc_*`, `dispatch_*`): valves are files | `qnx/boom/boom.c`: `main`, `attach_path` | 1:00, 2:05 |
| Close handler as the fail-safe, also when the client is killed | `qnx/boom/boom.c`: `io_close_ocb` | 1:45, 2:34 |
| Custom `devctl` commands | `qnx/common/boom_api.h`; `qnx/boom/boom.c`: `io_devctl` | 1:01 |
| Deferred replies to blocking reads (`_RESMGR_NOREPLY`, `MsgReply`), unblock (`_NTO_MI_UNBLOCK_REQ`) | `qnx/boom/boom.c`: `io_read`, `serve_waiters`, `io_unblock` | 1:06, 1:23 |
| Extended OCB (`ocb_calloc`, `ocb_free`) | `qnx/boom/boom.c`: `boom_ocb_calloc`, `boom_ocb_free` | |
| Message passing (`name_attach`, `MsgReceive`, `MsgReply`; `name_open`, `MsgSend`) | `qnx/spraysched/main.c`: `rx_loop`; `qnx/bridge/bridge.c`: `sched_send` | 0:58 |
| Pulses and a timer: the 1 ms tick | `qnx/spraysched/main.c`: `exec_thread` | 0:58 |
| Pulse handler in a dispatch loop: the driver's watchdog | `qnx/boom/boom.c`: `start_watchdog`, `watchdog_pulse` | 2:36 |
| Kernel timeout on a message (`TimerTimeout`) | `qnx/spraysched/main.c`: `boom_call` | |
| `SCHED_FIFO` priorities, `SCHED_SPORADIC` budget | `qnx/common/qutil.c`: `fifo_attr`; `qnx/bridge/bridge.c`: `start_det_sporadic` | 0:57, 2:42 |
| `procmgr_ability`, dropping root; path permissions | `qnx/common/qutil.c`: `drop_privileges`; `qnx/boom/boom.c`: `attach_path` | 2:05 |
| Shared memory object (`shm_open`, `mmap`) | `qnx/boom/boom.c`: `map_hardware` | 1:52 |
| System Launch and Monitor | `qnx/slm/spoton-slm.xml` | 1:03, 1:52 |
| UDP sockets on io-sock | `qnx/bridge/bridge.c`: `udp_socket` | 0:58 |

Times are in the demo video. Every row is explained in
[`docs/QNX_EVIDENCE.md`](docs/QNX_EVIDENCE.md).

## Results at a glance

On the QNX 8.0 guest, each scene's runs from one commit with a clean work tree. Share
of all the targets in a row's runs that each trigger mode hit:

| scene | experiments | runs | `full` (SpotOn) | `distance` | `time` |
|---|---|---|---|---|---|
| drone | E1-E3: constant 3, 5, 7 m/s, speed steps, a ramp | 18 | **98.9 %** of 1,116 weeds | 24.7 % | 78.7 % |
| sorter | S1-S3: constant 1, 2, 3 m/s, speed steps, a ramp, a stop | 21 | **99.7 %** of 728 defects | 73.1 % | 95.2 % |

- **Faults, mode `full`.** Scheduler killed while spraying: the driver shut the open
  valves at once, nothing sprayed outside a window (drone E8, sorter S4). Scheduler
  frozen: the watchdog closed them within its design limit (E8, S4). Valve driver
  killed: SLM restarted it, and it closed what was left open (E6).
- **Targets set before the runs.** Drone: 6 of 7 met. The missed one, edge error p95 at
  most 5 cm, is out of reach with the valve jitter we assume (5 ms, which alone is
  4.9 cm at 5 m/s); the scheduler's own share of the error is under 0.4 cm. Sorter: all
  7 met, among them a jet edge error p95 of at most 1 cm (measured: 0.27 to 0.35 cm).

All tables, what the runs show, and how to repeat them: [`docs/RESULTS.md`](docs/RESULTS.md).

## Run it

QNX SDP 8.0 and `qcc -Vgcc_ntox86_64`; the target is the SDP's *Quick Start Target
Image for QEMU* (x86_64) under KVM; the host runs Ubuntu 24.04, Python 3.12 and PX4
v1.18.0 SIH. Every step is in *Build and run* below.

```sh
(source ~/qnx800/qnxsdp-env.sh && make -C qnx)      # the QNX programs, built with qcc
scripts/run_qnx_vm.sh start                          # the QNX 8.0 guest
scripts/deploy_qnx.sh && scripts/qnx_ctl.sh start    # copy them over, start them under SLM
scripts/run_demo.sh --profile step7to3               # one drone flight
scripts/qnx_scene.sh sorter                          # the sorter's configuration, same binaries
scripts/run_demo.sh --config config/sorter.yaml --profile stop2   # one belt run
```

## Architecture

![Processes on the host and on the QNX guest, and what flows between them](docs/media/architecture.png)

Drawn by `scripts/draw_architecture.py`.

Processes and threads on QNX (priorities from `config/spoton.yaml`, section `sched`):

| process | thread | policy, priority | job |
|---|---|---|---|
| `spraysched` | exec | FIFO 60 | every 1 ms: read telemetry, update the plan, drive the valves |
| `boom` | resource manager | the client's priority while serving it; watchdog pulse at 55 | apply valve commands, log edges, close all valves if the scheduler is silent or gone |
| `bridge` | tel_rx | FIFO 50 | parse MAVLink, keep the offset between the autopilot's clock and the guest's, send telemetry to the scheduler |
| `spraysched` | rx | inherits the sender's priority | receive messages, hand them to exec through lock-free buffers |
| `bridge` | det_rx | sporadic 30, low 10, 2 ms per 20 ms | receive detections; the budget is a guard against a flood of them (experiment E5 did not show that it is needed) |
| `bridge` | out_tx, status | FIFO 20 | forward valve edges and status to the host |

The network stack of the target image (`io-sock`) runs at priority 21. Telemetry and
detections pass through it, so SpotOn can only be independent of work that runs below
21: that is where experiment E4 puts its CPU load (priority 15), and why the reporting
threads sit at 20.

The planning code (`qnx/spraysched/plan.c`, `core.c`) has no QNX dependency, so the
same source is compiled on the host for the unit tests.

How the bridge keeps the autopilot's clock and the guest's together, and how the
virtual test bed keeps its own clocks honest: [`docs/CLOCKS.md`](docs/CLOCKS.md).

## Build and run

### Versions

| part | version |
|---|---|
| QNX | QNX SDP 8.0 |
| Target | QEMU/KVM x86_64 guest, 4 virtual CPUs, 4 GB. Image: the SDP's *Quick Start Target Image for QEMU* (QNX Software Center package `com.qnx.qnx800.quickstart.qemu`, version 0.5.0), unpacked with its `unpack_qemu_image.sh` and used unmodified. `scripts/run_qnx_vm.sh` starts it with the QEMU arguments of the SDP's own launcher (`mkqnximage --run`), without the display device and with CPU model `host,+invtsc` (see [*Test bed clocks*](docs/CLOCKS.md#test-bed-clocks)). Network: libvirt bridge `virbr0`. |
| Toolchain | SDP 8.0 `qcc -Vgcc_ntox86_64` (GCC 12.2), `-std=gnu11 -Wall -Wextra -Werror` |
| Host | Ubuntu 24.04 (developed in WSL2 with KVM), Python 3.12 |
| Vehicle | PX4 v1.18.0, SIH quadrotor (`make px4_sitl_sih`), with three small patches in `third_party/px4/` |

No QNX software is part of this repository. You need your own myQNX account and QNX
SDP 8.0 licence (we used the free non-commercial licence).

### QNX SDP and target image

Install QNX Software Center, the SDP and the target image in the usual way, or with
`scripts/qnx_sdp_install.sh`, which drives QNX Software Center's command line tool as
described in QNX's guide for unattended installation:

```sh
scripts/qnx_sdp_install.sh qsc qnx-setup-lin.run --accept-eula   # QNX Software Center (installer from qnx.com)
scripts/qnx_sdp_install.sh login      # asks for the myQNX login, keeps it in ~/.qnx/myqnx.opts (mode 600)
scripts/qnx_sdp_install.sh license    # activates the licence keys of the account
scripts/qnx_sdp_install.sh mirror     # package lists
scripts/qnx_sdp_install.sh sdp        # SDP 8.0 into ~/qnx800
scripts/qnx_sdp_install.sh image      # QEMU target image into ~/qnx800/images/qemu/qemu (about 51 GB unpacked)
scripts/qnx_sdp_install.sh logout     # deletes the stored login
```

The guest uses bridged networking. Once, as root: add `allow virbr0` to
`/etc/qemu/bridge.conf` and make `/usr/lib/qemu/qemu-bridge-helper` setuid root, the
standard setup for unprivileged QEMU bridges.

### Host

Ubuntu packages used: `build-essential cmake ninja-build python3-venv git` for PX4 and
the unit tests, and `qemu-system-x86 libvirt-daemon-system sshpass` for the guest
(libvirt's default network provides the bridge `virbr0` and its DHCP server; the
scripts log in to the guest with `sshpass`).

```sh
scripts/setup_host.sh          # Python venv in host/.venv and packages; MAVLink C headers (pinned commit)
source host/.venv/bin/activate # for the python and pytest commands below
export PYTHONPATH=host
scripts/px4_build.sh           # clones PX4 v1.18.0, applies third_party/px4/*.patch, builds SIH
make -C tests test lib         # unit tests of the planning code, built with the host gcc
pytest -q tests
```

`SPOTON_VENV=<directory>` puts the venv somewhere else (on WSL, keep it on the Linux
file system); set it for every script and activate that directory instead.

### QNX guest

```sh
(source ~/qnx800/qnxsdp-env.sh && make -C qnx)   # qcc -Vgcc_ntox86_64, output in qnx/build/
scripts/run_qnx_vm.sh start    # boots the guest, stores its address in .guest_ip
scripts/m0_gate.sh             # optional: toolchain, network and a hello program on the guest
scripts/deploy_qnx.sh          # copies binaries, spoton.conf and the SLM file to /data/spoton
scripts/qnx_ctl.sh start       # starts boom, spraysched and bridge under SLM
scripts/qnx_ctl.sh status      # /dev/boom, process list, SLM view
scripts/qnx_ctl.sh threads     # thread priorities and policies (pidin)
scripts/qnx_perms_demo.sh      # who may open a valve, read the edge stream, or neither
```

The build runs in a subshell because `qnxsdp-env.sh` unsets `PYTHONPATH`, which the
`python` commands below need. The scripts set up the SDP environment themselves.

The scripts log in as the image's normal user (`qnxuser`) and use `sudo` for the steps
that need root; the image is not modified. SpotOn's files live in `/data/spoton`. The
three processes start as root only to obtain the abilities they need and then run as
users 801 to 803 (`qnx/common/qutil.c`: `drop_privileges`).

### One flight

```sh
scripts/run_demo.sh --profile const5
```

This starts PX4, flies three lanes over the generated field at 5 m/s, and writes a run
directory in `experiments/runs/` with the logs and `metrics.json`. Other profiles:
`const3`, `const7`, `step7to3`, `step3to7`, `ramp3to7`.

`--rerun connect` shows the flight live in a running Rerun viewer. `--rerun save` writes
two recordings into the run directory, and `rerun <run directory>/*.rrd` opens them:

![A recorded flight in Rerun: field map, camera frame, scheduler status and speed](docs/media/rerun.png)

*The third lane of a flight with a speed step from 7 to 3 m/s, recorded with
`--rerun save`. Top: the field, north to the right, with the vehicle's track, the
camera's footprint and, side by side in three colours, where the spray of each trigger
mode lands by the nominal valve model. Bottom: the camera frame with the detections,
the status that the scheduler reports, and the speed. The counters in the status panel
are SpotOn's own diagnostics on a virtual test bed, not measurements of the operating
system (see* The target is a virtual machine *in [`docs/RESULTS.md`](docs/RESULTS.md#assumptions-and-limitations)).*

Before every flight on the guest the runner measures the guest's clock against the
host's (`python -m spoton.clockcheck`) and refuses to fly when the two differ by more
than a pair of crystal oscillators would. After the flight the evaluator checks, in
the recording, that the simulated autopilot's clock ran evenly and that the camera and
the evaluation worked in one ground-truth frame. The results are kept in
`metrics.json` (`timing.clock_check`, `timing.clocks`, `truth_frame`); see
[`docs/CLOCKS.md`](docs/CLOCKS.md) and *One ground-truth frame* in
[`docs/RESULTS.md`](docs/RESULTS.md#assumptions-and-limitations).

On the guest, while a flight is running (`run_qnx_vm.sh root` runs a command there as
root; the nozzle files are closed to other users):

```sh
scripts/run_qnx_vm.sh root /data/spoton/bin/boomctl state      # valve state and counters
scripts/run_qnx_vm.sh root /data/spoton/bin/boomctl events -n  # live edge stream from /dev/boom/events
scripts/run_qnx_vm.sh root cat /dev/boom/0                     # state of one nozzle
```

### The sorter scene

```sh
scripts/qnx_scene.sh sorter        # the guest takes config/sorter.yaml (restarts its processes)
scripts/run_demo.sh --config config/sorter.yaml --profile const2
scripts/qnx_scene.sh drone         # back to the drone scene
```

The belt simulator stands in for PX4, so this needs neither PX4 nor a flight: one belt
run takes about a minute. Profiles: `const1`, `const2`, `const3`, `step3to1`,
`step1to3`, `ramp1to3`, `stop2`. The runner refuses to start when the guest's
configuration is not the scene's. How the drone maps onto a belt, and what is assumed:
[`docs/SORTER.md`](docs/SORTER.md).

## Reproduce the experiments

```sh
scripts/run_experiments.py --list
scripts/run_experiments.py --suite core                  # drone E1-E3: speed profiles, three seeds each
scripts/run_experiments.py --suite faults                # drone E4-E10: load, flood, kills, calibration error
scripts/run_experiments.py --scene sorter --suite all    # sorter S1-S4
```

Each suite writes its tables and charts to `experiments/summary/` or
`experiments/summary_sorter/`. What each experiment does, how long a suite takes, and
when a run is set aside and flown again: [`docs/RESULTS.md`](docs/RESULTS.md#reproduce-the-experiments).

## Assumptions

- **Valve and spray models are assumptions,** values we chose, not measurements
  (`config/spoton.yaml` and `config/sorter.yaml`, sections `planner` and `plant`).
  - Drone: the valve opens in 60 ms and closes in 40 ms, with a jitter of 5 ms, and
    the droplets drift for 0.12 s. This is a slow valve, on the safe side of published
    figures: TeeJet gives a response time of 6 to 12 ms for its DynaJet high-flow PWM
    nozzle valve
    ([data sheet DS116280-12](https://www.teejet.com/-/media/dam/agricultural/usa/technical-documentation/product-data-sheet/ds116280-12.pdf)),
    and Rahimi Azghadi et al. measured 21.53 ms (standard deviation 1.70 ms) until the
    solenoid of their spot-spraying robot engaged ("Precision robotic spot-spraying",
    *Computers and Electronics in Agriculture* 235 (2025) 110365,
    [open copy](https://researchonline.jcu.edu.au/89739/1/89739.pdf)). A slower valve
    makes the timing harder, not easier. Experiment E9 shows what a lag or drift that
    is wrong costs.
  - Sorter: air jets that open in 4 ms and close in 3 ms, an air pulse that reaches
    the item 1 ms later, a belt drive and an encoder. The published figures they were
    compared with are in [`docs/SORTER.md`](docs/SORTER.md).
- **Everything is simulated.** No sprayer, belt or valve hardware was used. The QNX side
  runs in a QEMU/KVM virtual machine; its counters are SpotOn's self-diagnostics, not
  measurements of the operating system.
- **No comparison between operating systems** and no timing figure of QNX itself: every
  comparison is between SpotOn's own trigger modes or configurations.

The full list, from the camera model to the swath overlap:
[`docs/RESULTS.md`](docs/RESULTS.md#assumptions-and-limitations).

## Codelab

[`codelab/README.md`](codelab/README.md): *a fail-safe actuator device with a QNX
resource manager*. In about 170 lines of C you build `/dev/valve`, a file that is a
valve: `resmgr_attach`, `io_write`, a custom `devctl`, the fail-safe in
`io_close_ocb` that closes the valve when its client dies, and permissions. Checked
step by step on the QNX 8.0 QEMU target, with the output of every step.

## Repository layout

```
config/spoton.yaml     all parameters of the drone scene
config/sorter.yaml     the sorter scene: extends spoton.yaml, replaces the sections it names
qnx/common/            protocol, IPC and driver headers, clock alignment, config parser
qnx/bridge/            UDP to QNX messages (MAVLink and SPOT parsing)
qnx/spraysched/        plan.c and core.c (plain C), main.c (QNX executor)
qnx/boom/              /dev/boom resource manager
qnx/tools/             boomctl, cpuhog, spotsup
qnx/slm/               SLM configuration
host/spoton/           relay, mission, field, belt simulator, camera, detector, recorder,
                       evaluator, report
scripts/               guest VM, PX4, deploy, demo, experiments, fault injection
tests/                 unit tests (host gcc and pytest)
codelab/               the resource manager codelab
experiments/           summaries of the experiments (summary/, summary_sorter/)
docs/                  RESULTS, CLOCKS, SORTER, QNX_EVIDENCE; the specification and the
                       progress notes
video/                 the demo video as a HyperFrames project: scenes, captions, replay data
```

## License

MIT, see `LICENSE`.

Third-party software, not included in this repository unless noted:

| software | license | use |
|---|---|---|
| PX4-Autopilot v1.18.0 | BSD-3-Clause | vehicle simulation; our patches are in `third_party/px4/` |
| MAVLink `c_library_v2` | MIT | headers fetched by `scripts/fetch_mavlink.sh` for the QNX bridge |
| MAVSDK-Python, pymavlink | BSD-3-Clause, LGPL-3.0 | mission and relay on the host |
| Rerun | MIT or Apache-2.0 | visualisation |
| NumPy, OpenCV, Matplotlib, PyYAML | their own licences | host tools |

QNX SDP 8.0 is commercial software from BlackBerry QNX and is used under the
hackathon's licence terms.
