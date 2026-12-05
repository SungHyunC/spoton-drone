# SpotOn Drone

**A spray drone that opens each nozzle only over a weed. QNX 8.0 schedules every valve
edge by distance along the flight path and executes it on a 1 ms tick.**

Entry for the QNX Global Hackathon 2026, category *Robotics & Medical*.

> **Project status (2026-12-06).** Everything builds with `qcc` and runs on the QNX 8.0
> guest: bridge, scheduler and valve driver start under SLM, and complete flights have
> been flown against them, including every fault experiment as a procedure check.
> **The Results section is still empty.** The first flights showed that the clocks of
> our virtual test bed were not steady (see *Assumptions and limitations*), so no
> number from them is published; the experiments will be flown again once the
> pre-flight clock check passes.

## Why

A spray drone moves at 3 to 7 m/s. At 7 m/s a valve that opens 10 ms late puts the
spray 7 cm past the weed. Three things move the landing point:

- the valve takes time to open and close,
- the droplets keep part of the vehicle's forward speed while they fall,
- the vehicle changes speed between the detection and the spray.

A valve command sent "N milliseconds after the camera saw the weed" is right at one
speed only. SpotOn plans in distance instead: each detection becomes a window on the
ground, and the scheduler opens the valve at the moment that makes the spray land on
the window at the current speed.

## What it does

- **Three trigger modes run side by side** on three virtual valve banks, with the same
  detections and the same flight, so they can be compared directly:

  | bank | mode | when the valve opens |
  |---|---|---|
  | 0 | `full` (SpotOn) | when the predicted landing point reaches the window. The prediction carries the last reported position forward to the present and uses the valve lag, the droplet drift and the current speed |
  | 1 | `distance` | when the last reported position is a fixed distance before the window. That lead is the lag and drift correction for the nominal speed (5 m/s), and the position is used as reported, not carried forward |
  | 2 | `time` | at a time that is computed once, when the detection arrives, from the speed at that moment (with the same lag and drift correction) |

  The two baselines are our own simplifications of the trigger, not other products.

- **Failsafes.** All valves close when telemetry stops. When the detector stops (no
  heartbeat, or no new camera frames), the scheduler either finishes the windows it
  already has and then stays closed, or switches to blanket spraying; this is a
  configuration choice. When the scheduler process dies, the valve driver sees its
  connection close and shuts every valve at once. When the scheduler is alive but
  silent, a watchdog in the driver closes everything after 50 ms without a keep-alive.
- **Restart.** SLM restarts the process that died, and only that one. The valve state
  lives in a shared memory object, so a restarted driver finds valves that were left
  open and closes them; the scheduler reopens the driver and continues with the
  windows that are still ahead. A restarted scheduler begins by closing all valves,
  and the bridge repeats the run to it; windows it had planned but not yet sprayed
  are lost.
- **Experiments.** A script flies the same field repeatedly with different speed
  profiles and injected faults and writes tables and charts
  (`scripts/run_experiments.py`).

The vehicle is a PX4 quadrotor in the SIH simulator. The field, the camera and the
weed detector run on the host PC. The spray control runs on QNX.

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
| `bridge` | det_rx | sporadic 30, low 10, 2 ms per 20 ms | receive detections; a flood of detections cannot starve telemetry |
| `bridge` | out_tx, status | FIFO 20 | forward valve edges and status to the host |

The network stack of the target image (`io-sock`) runs at priority 21. Telemetry and
detections pass through it, so SpotOn can only be independent of work that runs below
21: that is where experiment E4 puts its CPU load (priority 15), and why the reporting
threads sit at 20.

The planning code (`qnx/spraysched/plan.c`, `core.c`) has no QNX dependency, so the
same source is compiled on the host for the unit tests.

### Two clocks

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

## QNX evidence

Where the code uses QNX-specific features.

| feature | file: function | used for |
|---|---|---|
| Resource manager (`dispatch_create`, `iofunc_func_init`, `iofunc_attr_init`, `resmgr_attach`, `dispatch_block`, `dispatch_handler`) | `qnx/boom/boom.c`: `main`, `attach_path` | the valves are files: `echo 1 > /dev/boom/2` |
| Custom `devctl` commands | `qnx/common/boom_api.h`; `qnx/boom/boom.c`: `io_devctl` | set several nozzles of a bank at once with a tag (window, planned position), keep-alive, all off, read state |
| Blocking read with a deferred reply (`_RESMGR_NOREPLY`, later `MsgReply`), unblock handling (`MsgInfo`, `_NTO_MI_UNBLOCK_REQ`) | `qnx/boom/boom.c`: `io_read`, `serve_waiters`, `io_unblock`, `io_close_ocb` | `/dev/boom/events` streams valve edges to readers |
| Extended OCB (`iofunc_funcs_t` with `ocb_calloc`/`ocb_free`) | `qnx/boom/boom.c`: `boom_ocb_calloc`, `boom_ocb_free` | every reader has its own position in the edge log; the driver knows which client drives the valves |
| Close of a client's connection, also when the client is killed (`close_ocb` handler) | `qnx/boom/boom.c`: `io_close_ocb` | the driver closes every valve the moment the scheduler process is gone, without waiting for a timeout |
| Synchronous message passing (`name_attach`, `MsgReceive`, `MsgReply`, `MsgError`; `name_open`, `MsgSend`) | `qnx/spraysched/main.c`: `rx_loop`; `qnx/bridge/bridge.c`: `sched_send` | bridge to scheduler IPC with priority inheritance |
| Pulses and timers (`ChannelCreate`, `ConnectAttach`, `SIGEV_PULSE_INIT`, `timer_create`, `MsgReceivePulse`) | `qnx/spraysched/main.c`: `exec_thread` | the 1 ms executor tick |
| Pulse handler in the dispatch loop (`pulse_attach`, `message_connect`, `timer_create`) | `qnx/boom/boom.c`: `start_watchdog`, `watchdog_pulse` | dead-man watchdog of the valve driver |
| Kernel timeout on a message (`TimerTimeout` with `_NTO_TIMEOUT_SEND \| _NTO_TIMEOUT_REPLY`) | `qnx/spraysched/main.c`: `boom_call` | the executor never waits more than 5 ms for the driver |
| `SCHED_FIFO` priorities | `qnx/common/qutil.c`: `fifo_attr`, `self_fifo`; used in all three processes | importance order of the threads (table above) |
| `SCHED_SPORADIC` (`sched_ss_low_priority`, `sched_ss_repl_period`, `sched_ss_init_budget`, `sched_ss_max_repl`) | `qnx/bridge/bridge.c`: `start_det_sporadic` | limits the CPU share of the detection receiver |
| `procmgr_ability` and dropping root (`setgid`, `setuid`) | `qnx/common/qutil.c`: `drop_privileges`; called from `main` in `boom.c`, `spraysched/main.c`, `bridge.c` | all three processes run as non-root users |
| Path permissions (uid, gid, mode in `iofunc_attr_t`) | `qnx/boom/boom.c`: `attach_path`, `main` | only group `spray` may drive valves; the bridge (group `spraylog`) may only read the edge stream |
| Shared memory object (`shm_open`, `mmap`) | `qnx/boom/boom.c`: `map_hardware` | virtual valve registers that survive a restart of the driver |
| System Launch and Monitor | `qnx/slm/spoton-slm.xml` | ordered start (boom, spraysched, bridge); restart of the process that died, and only that one (`stateless` dependencies) |
| UDP sockets (io-sock, `-lsocket`) | `qnx/bridge/bridge.c`: `udp_socket`, `tel_rx_thread`, `det_rx_thread`, `out_tx_thread` | MAVLink and SPOT traffic |

`qnx/tools/spotsup.c` is a small supervisor of our own (`posix_spawn`, `waitpid`) with
the same start order and restart behaviour. The experiment script uses it when it needs
to start the processes with non-default options.

## Results

**Not measured yet.** The numbers for this section come from
`scripts/run_experiments.py --target qnx --suite all`, which writes
`experiments/summary/summary.md` and the charts. They will be copied here once the
QNX guest is running.

What will be reported, and what will not:

- Reported: SpotOn's own metrics per trigger mode: share of weeds hit, position error
  of the spray strips, litres used compared with blanket spraying, and the counters
  the scheduler keeps about itself (missed ticks, dropped detections, failsafe time).
- Compared: only our own trigger modes with each other, and two design ablations
  (executor priority below a CPU load; detection receiver without the sporadic budget).
- Not reported: any timing or performance figure of the operating system, and any
  comparison between operating systems.

All results are simulation results. See *Assumptions and limitations*.

## Build and run

### Versions

| part | version |
|---|---|
| QNX | QNX SDP 8.0 |
| Target | QEMU/KVM x86_64 guest, 4 virtual CPUs, 4 GB. Image: the SDP's *Quick Start Target Image for QEMU* (QNX Software Center package `com.qnx.qnx800.quickstart.qemu`, version 0.5.0), unpacked with its `unpack_qemu_image.sh` and used unmodified. `scripts/run_qnx_vm.sh` starts it with the QEMU arguments of the SDP's own launcher (`mkqnximage --run`), without the display device and with CPU model `host,+invtsc` (see *Test bed clocks* below). Network: libvirt bridge `virbr0`. |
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

```sh
scripts/setup_host.sh          # Python venv and packages; MAVLink C headers (pinned commit)
scripts/px4_build.sh           # clones PX4 v1.18.0, applies third_party/px4/*.patch, builds SIH
make -C tests test lib         # unit tests of the planning code, built with the host gcc
PYTHONPATH=host pytest -q tests
```

### QNX guest

```sh
source ~/qnx800/qnxsdp-env.sh
make -C qnx                    # qcc -Vgcc_ntox86_64, output in qnx/build/
scripts/run_qnx_vm.sh start    # boots the guest, stores its address in .guest_ip
scripts/m0_gate.sh             # optional: toolchain, network and a hello program on the guest
scripts/deploy_qnx.sh          # copies binaries, spoton.conf and the SLM file to /data/spoton
scripts/qnx_ctl.sh start       # starts boom, spraysched and bridge under SLM
scripts/qnx_ctl.sh status      # /dev/boom, process list, SLM view
scripts/qnx_ctl.sh threads     # thread priorities and policies (pidin)
scripts/qnx_perms_demo.sh      # who may open a valve, read the edge stream, or neither
```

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
`const3`, `const7`, `step7to3`, `step3to7`, `ramp3to7`. Add `--rerun save` for a Rerun
recording.

Before every flight on the guest the runner measures the guest's clock against the
host's (`python -m spoton.clockcheck`) and refuses to fly when the two differ by more
than a pair of crystal oscillators would. After the flight the evaluator checks, in
the recording, that the simulated autopilot's clock ran evenly and that the camera and
the evaluation worked in one ground-truth frame. The results are kept in
`metrics.json` (`timing.clock_check`, `timing.clocks`, `truth_frame`); see *One
ground-truth frame* and *Test bed clocks* below.

On the guest, while a flight is running:

```sh
boomctl state                  # valve state and counters
boomctl events                 # live edge stream from /dev/boom/events
cat /dev/boom/0                # state of one nozzle
```

## Reproduce the experiments

```sh
scripts/run_experiments.py --list
scripts/run_experiments.py --suite core      # E1-E3: speed profiles, three seeds each
scripts/run_experiments.py --suite faults    # E4-E10: load, flood, kills, calibration error
python -m spoton.report                      # tables and charts in experiments/summary/
```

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
| E10 | telemetry cut for 300 ms |

A run that already has `metrics.json` is skipped, so an interrupted suite can be
restarted.

## Assumptions and limitations

- **Valve and spray model are assumptions.** Valve opening lag 60 ms, closing lag
  40 ms, jitter 5 ms, and the droplet drift constant 0.12 s are values we chose, not
  measurements of a real valve or nozzle (`config/spoton.yaml`, sections `planner` and
  `plant`). E9 shows how the result changes when these values are wrong.
- **Everything is simulated.** The vehicle is PX4 SIH. The valves are a shared memory
  object. No real sprayer was used.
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
  and flown again, like one that fails the clock check below.
- **Swath overlap.** Lanes are 1.9 m apart under a boom that sprays 2.0 m, so
  neighbouring passes overlap by 10 cm. The position estimate wanders a few
  centimetres sideways between two passes, and without overlap a strip between them
  can stay dry. Weeds in the overlap are sprayed twice.
- **PX4 patches.** `third_party/px4/` holds three patches: a time stamp in the true
  state message, lower noise on the simulated GPS and IMU (to stand in for an RTK
  receiver and a vibration-isolated IMU), and even pacing of the simulator loop
  against the host's raw monotonic clock.
- **No wind.**
- **Test bed clocks.** SpotOn maps the autopilot's time stamps onto the scheduler's
  clock and relies on both clocks running evenly, as two crystal oscillators do. A
  virtual test bed has to be built so that this holds. On our development PC (WSL2)
  two time services steered the host's clock against each other, by up to 3 % for
  seconds at a time, and at first both the simulated autopilot and the guest followed
  it, which made every early flight useless. The test bed no longer uses that clock:
  - the simulated autopilot is paced against the host's `CLOCK_MONOTONIC_RAW`, which
    no time service adjusts (`third_party/px4/sih_realtime_pacing.patch`);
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
  with fewer than 2 such messages per second, are listed in the summary. These are
  properties of the virtual test bed, not of the guest system.

  The evaluator does not take the scheduler's word for the time of a valve edge. It
  maps the scheduler's clock to the recorder's and the recorder's to the autopilot's
  from the arrival times of their datagrams (`host/spoton/evaluator.py`:
  `retime_edges`), and reports how far the scheduler's own estimate was from that
  (`timing.sched_clock_est_err_ms`).
- **The target is a virtual machine.** Its virtual CPUs are threads of the host, which
  can pause them for milliseconds. SpotOn's executor counts ticks that start late
  (`overruns`); on this test bed that counter also contains such pauses. It is
  reported as SpotOn's self-diagnostic, not as a property of the operating system.

## Repository layout

```
config/spoton.yaml     all parameters
qnx/common/            protocol, IPC and driver headers, clock alignment, config parser
qnx/bridge/            UDP to QNX messages (MAVLink and SPOT parsing)
qnx/spraysched/        plan.c and core.c (plain C), main.c (QNX executor)
qnx/boom/              /dev/boom resource manager
qnx/tools/             boomctl, cpuhog, spotsup
qnx/slm/               SLM configuration
host/spoton/           relay, mission, field, camera, detector, recorder, evaluator, report
scripts/               guest VM, PX4, deploy, demo, experiments, fault injection
tests/                 unit tests (host gcc and pytest)
docs/                  specification (Korean) and progress notes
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
