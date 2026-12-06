# SpotOn Drone

**A spray drone that opens each nozzle only over a weed. QNX 8.0 schedules every valve
edge by distance along the flight path and executes it on a 1 ms tick.**

Entry for the QNX Global Hackathon 2026, category *Robotics & Medical*.

<!-- Demo video: add the link here once the video is uploaded. -->

![One stretch of a recorded flight: the vehicle passes and three trigger modes spray](docs/media/sprayanim.gif)

*One 12 m stretch of a recorded flight (`E2-step7to3-s1`, last lane), at half speed.
Blue is where the spray landed by the plant model. The vehicle has braked from 7 to
3 m/s shortly before this stretch, and its speed is still settling. `full` hits all 7
weeds. `distance`, whose lead is right at 5 m/s, sprays about 30 cm early. `time`
sprays about 10 cm late: it set each timer when the camera first saw the weed, 5 m
earlier, when the vehicle was a few percent slower. Whole flight: 67, 9 and 48 of 69
weeds. Drawn by `python -m spoton.sprayanim`.*

> **Project status (2026-12-06).** Everything builds with `qcc` and runs on the QNX 8.0
> guest: bridge, scheduler and valve driver start under SLM. The *Results* come from
> 54 complete flights against that guest, all flown from one commit. Everything
> is simulated: there is no real sprayer, and the valve and spray models are
> assumptions.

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
| `bridge` | det_rx | sporadic 30, low 10, 2 ms per 20 ms | receive detections; the budget is a guard against a flood of them (experiment E5 did not show that it is needed) |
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

54 flights, all flown from one commit (`49fb382`, clean work tree) with the scheduler,
the valve driver and the bridge on the QNX 8.0 guest:

- 18 for the trigger modes (E1 to E3): six speed profiles, each on three generated
  fields;
- 36 with an injected fault, or with one of our own design choices switched off (E4 to
  E10).

`python -m spoton.report` wrote the tables. All of them, with every counter, are in
[`experiments/summary/summary.md`](experiments/summary/summary.md).

After these flights we changed how the simulator makes up for a stall, and widened
the evaluator's check of the simulated clock (*Test bed clocks*). The recordings were
then evaluated again: all 54 pass the wider check, and no other number changed.

**These are simulation results.** The vehicle is simulated, and the valve lag, the
valve jitter and the droplet drift are assumptions (*Assumptions and limitations*). A
weed counts as hit when the spray strips cover at least 90 % of its disc. The evaluator
places the strips on the simulator's true trajectory with the assumed valve and drift;
the scheduler only ever sees the autopilot's estimate.

### Trigger modes (E1 to E3)

The three modes run in the same flight, on three valve banks, with the same detections.

![Share of weeds hit, by speed profile and trigger mode](experiments/summary/hit_rate.png)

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
more times, in fresh-clone checks of this README. Each time `full` hit 185 of the 186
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

![Where the spray landed in one stretch of a flight, one strip per trigger mode](docs/media/spraymap.png)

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

### What is not reported

No timing or performance figure of the operating system, and no comparison between
operating systems. Every comparison above is between SpotOn's own trigger modes or
between two of its own configurations. The times in the fault section are those of
SpotOn's own mechanisms (its watchdog, its failsafes, its valve model). The counters
that the scheduler keeps about itself are listed in `experiments/summary/summary.md` as
self-diagnostics; they were counted on a virtual machine inside a virtual machine and
say nothing about the operating system.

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
system (see* The target is a virtual machine *below).*

Before every flight on the guest the runner measures the guest's clock against the
host's (`python -m spoton.clockcheck`) and refuses to fly when the two differ by more
than a pair of crystal oscillators would. After the flight the evaluator checks, in
the recording, that the simulated autopilot's clock ran evenly and that the camera and
the evaluation worked in one ground-truth frame. The results are kept in
`metrics.json` (`timing.clock_check`, `timing.clocks`, `truth_frame`); see *One
ground-truth frame* and *Test bed clocks* below.

On the guest, while a flight is running (`run_qnx_vm.sh root` runs a command there as
root; the nozzle files are closed to other users):

```sh
scripts/run_qnx_vm.sh root /data/spoton/bin/boomctl state      # valve state and counters
scripts/run_qnx_vm.sh root /data/spoton/bin/boomctl events -n  # live edge stream from /dev/boom/events
scripts/run_qnx_vm.sh root cat /dev/boom/0                     # state of one nozzle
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

The commands expect the Python environment of *Host* above. A flight takes two to three
minutes with its preparation and evaluation: on our PC the 18 flights of the core suite
took about 44 minutes and the 36 of the fault suite about 83 minutes.

- A run that already has `metrics.json` is skipped, so an interrupted suite can be
  started again and flies only what is missing.
- A flight whose recording fails a check of the test bed (*Test bed clocks* and *One
  ground-truth frame* below) is moved to `experiments/runs_discarded/`, listed in the
  summary, and flown again, at most twice. The rule looks only at the checks, never at
  what the flight achieved.
- A flight that ends without a result is reported as failed at the end of the suite.
  While we flew the 54 flights this happened once. In the first attempt at
  `E1-const5-s2` the PX4 simulator stopped advancing its time while the vehicle
  hovered after take-off.
  Without telemetry the scheduler went into its telemetry failsafe and kept every
  valve closed until the mission script gave up at its time limit. We did not find the
  cause inside PX4. The flight was flown again, and the first recording is not part of
  the results.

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
- **Test bed clocks.** SpotOn maps the autopilot's time stamps onto the scheduler's
  clock and relies on both clocks running evenly, as two crystal oscillators do. A
  virtual test bed has to be built so that this holds. On our development PC (WSL2)
  two time services steered the host's clock against each other, by up to 3 % for
  seconds at a time, and at first both the simulated autopilot and the guest followed
  it, which made every early flight useless. The test bed no longer uses that clock:
  - the simulated autopilot is paced against the host's `CLOCK_MONOTONIC_RAW`, which
    no time service adjusts, and it makes up for a simulation step that ends late, so
    that its clock does not lose the time (`third_party/px4/sih_realtime_pacing.patch`);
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
  with fewer than 2 such messages per second, are listed in the summary. It looks at
  the recording from 66 s before the first valve edge, which is as far back as the
  bridge's clock alignment remembers, or from the first `TIMESYNC` if that came later,
  to the last edge. These are properties of the virtual test bed, not of the guest
  system.

  The bridge aligns the two clocks with time stamps that travel one way, so it takes
  the least-delayed arrival of the last 64 s as the clock offset
  (`qnx/common/clocksync.c`). When the autopilot's clock falls behind in one step, the
  bridge cannot tell that from a link that became slower, and it keeps the earlier
  offset until those 64 s have passed. A crystal-driven clock does not do this. Our
  simulated one did. In the first seconds after a start, PX4's simulation loop is
  sometimes held for tens of milliseconds, and on the first start in a new build
  directory for more than 50 ms; the pacing patch then began a new time line instead
  of catching up. We found this when we followed the steps of this README in a fresh
  clone, after the 54 flights. In that flight the simulated clock fell 57 ms behind,
  the scheduler's clock offset stayed 57 ms off for 66 s, and `full` hit 29 of 69
  weeds. The check of the recording then looked only at the 10 s before the first
  edge and passed the flight. Since then the patch catches up, and the check covers
  the bridge's memory. Evaluated again with this check, the recordings of the 54
  flights all pass it (the simulated clock strayed 0.38 ms at most), and no other
  number changed.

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
