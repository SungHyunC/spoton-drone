# SpotOn Drone: Design Specification (SPEC)

- Version 0.20 (2026-12-12). When you change this document, record it in the change history at the bottom.
- Priority labels:
  - **MUST**: Tier 1. Without it we cannot submit.
  - **SHOULD**: Tier 2. It adds a lot to the score.
  - **COULD**: Tier 3. Only when time is left.
- **(VERIFY)** marks a fact not yet checked on the real thing. Check it in the documentation or by running it before you rely on it, and record the result in `docs/progress/`.

---

## 1. Goal and demo story

**One sentence (used verbatim in the README and on Devpost):**
> SpotOn is a QNX 8.0 spray-timing controller that makes a (simulated) agricultural drone hit weeds, not soil: it schedules every nozzle edge by distance travelled, compensates valve lag and droplet drift, and fails safe when anything upstream breaks.

**The problem**
- Spot spraying puts chemical only on weeds and so uses less of it.
- A drone is fast (3–7 m/s) and its speed keeps changing. A valve also needs tens of ms to open, and the spray drifts forward while it falls. "Spray when you see it" therefore misses.
- At 7 m/s a 10 ms error is 7 cm. A weed has a radius of 4–15 cm, so centimetre-level timing decides the hit.
- Use a statistic (for example the share of chemical saved) only when its source has been checked.

**The solution (SpotOn)**
1. The host GPU finds the weeds in the camera image and sends them in **world coordinates**. Detection latency therefore does not affect accuracy; it only uses up some of the look-ahead distance.
2. `spraysched` on QNX turns each weed into a **distance window** per nozzle. Every 1 ms it predicts "where would the spray land if I commanded now?" and opens and closes the nozzle accordingly.
3. The `/dev/boom` resource manager drives the valves and records every edge (open/close) with a timestamp.
4. If any component dies or runs late, the system reaches a safe state within a fixed time. The safe state is spraying off, or blanket spraying, as the user chooses.

**Demo scenes**
- **Three algorithms process the same flight and the same detections at the same time.**
  - bank 0 = SpotOn `full`. This is the real boom.
  - bank 1 = `distance`, bank 2 = `time`. These are shadow booms.
  - The comparison is three coloured spray strips on the map.
- **A pass where the speed changes from 7 to 3 m/s:** the `time` method misses and SpotOn hits.
- **Fault demos:**
  - `slay boom` → SLM restarts it.
  - Kill the detector → fallback behaviour.
  - Run a CPU-load app inside QNX → spray accuracy stays the same.

## 2. Scope

**We do (MUST)**
- An offboard lawnmower flight of a PX4 SIH quadrotor
- A synthetic field (with weed and crop ground truth), a 2.5D camera, an HSV detector
- On the QNX side:
  - `bridge`, `spraysched` (three modes at once), the `boom` resource manager
  - Start and restart through SLM
- An evaluator: hit rate, edge error (cm), chemical use, crop contacts, self-diagnostic counters
- An experiment suite with figures, an English README, a video under 3 minutes

**We do not do**
- A real drone or valve hardware. We do not change PX4's flight control either.
- A fluid-dynamics spray model. We use a simple model and state the assumptions.
- Measuring or comparing the performance of QNX itself (licence rule, AGENTS.md absolute rule 3)
- Multiple drones, 3D terrain, a real GPS/RTK error model

## 3. System structure

```
 HOST (Ubuntu, Ryzen 7 7800X3D, RTX 4070 Ti Super)        QNX 8.0 GUEST (QEMU/KVM x86_64, virbr0)

 [PX4 SITL + SIH quad]
   | GCS link (local 18570 <-> remote 14550)
   v
 [mav_relay.py :14550] ---- MAVLink (raw UDP) ----------> [bridge.tel_rx  SCHED_FIFO]  :14550
   | tee -> 127.0.0.1:14600 (recorder)                          | MsgSend (name_open "spoton/sched")
   | tee -> 127.0.0.1:14601 (perception)                        v
   |                                                       [spraysched]
 [mission.py  MAVSDK]  --API link 14540--> PX4               rx thread : TEL -> seqlock snapshot
                                                             rx thread : DET -> SPSC ring -> executor
 [perception.py]                                             exec      : 1 ms pulse timer, SCHED_FIFO high
   pose -> 2.5D camera -> detector (GPU)                        | devctl SET / KEEPALIVE (per tick)
   -> SPOT DET + HB (10 Hz) ----- UDP --------------------> [bridge.det_rx SCHED_SPORADIC] :15100
                                                                v
                                                           [boom  resource manager]
                                                             /dev/boom/ctl   /dev/boom/0..3   /dev/boom/events
                                                             virtual HW registers in shm, 50 ms dead-man
 [recorder.py + Rerun live view]  <-- SPOT EDGE/STATUS --- [bridge.out_tx] <- read /dev/boom/events
   :15000                                                  [SLM] ordered start + restart on death
 [evaluator.py / report.py]  -> metrics.json, figures
```

**Design principles**
- QNX sees only two things of the outside world: **MAVLink** and **SPOT UDP**. If PX4 is replaced by another simulator, the QNX code does not change (§12, kinesim).
- Physics (valve lag, fall, true position) lives only in the **host evaluator**. The QNX side handles only commands and timestamps, as it would on real equipment.

## 4. Components

### 4.0 Development environment (M0)

**QNX SDP 8.0**
- The user installs it with a myQNX account through QNX Software Center. The location is `~/qnx800`; the licence is the free non-commercial QNX Everywhere licence.
- The agent does not install, log in or accept licences on the user's behalf.

**QNX guest** (as checked in the documentation on 2026-12-03)
- **Method A (first): the QSTI QEMU package**
  - Install the `com.qnx.qnx800.quickstart.qemu` package through QNX Software Center (the user does this). The host is Ubuntu 22.04/24.04.
  - Start it with the package's `unpack_qemu_image.sh` → `source ~/qnx800/qnxsdp-env.sh` → `mkqnximage --run`, in that order. There is no separate run script.
  - The console login is root/root.
  - The documentation does not mention SSH. According to QNX's public image-build repository (gitlab.com/qnx/custom-target-image-builds), sshd has `PermitRootLogin no`, so connect as `qnxuser`/`qnxuser` (VERIFY).
- **Method B (M4–M5): a custom image with `mkqnximage`**
  - Add `--ssh-ident=<public key>` and `--extra-dirs=<our files>` to `mkqnximage --type=qemu --arch=x86_64`, to put our binaries, configuration and SLM files into the image.
  - Run it with `--run` (`--run=-h` for no display) and get the guest IP with `--getip`. There is no `--ip` option.
  - The default accounts are root, qnxuser and user1–6; the password equals the account name.
- **Network:**
  - The QNX Everywhere QEMU documentation uses `-netdev bridge,br=virbr0` (the libvirt default bridge).
  - `/etc/qemu/bridge.conf` needs `allow virbr0`, and the documentation example runs with `sudo qemu-system-x86_64`.
  - If virbr0 is missing, start the libvirt default network (needs the user's approval).
- **Common requirements:**
  - KVM acceleration (`/dev/kvm`)
  - Able to reach the host at `192.168.122.1`
  - SSH access works
  - `uname -a` shows QNX 8.0
  - 4 vCPUs, 2 GB RAM or more
- **Work as root:** start drivers as root from the console, with `su`, or from SLM at boot. Each process drops its privileges itself right after it starts (§4.3).
- Record the commands actually used in `scripts/run_qnx_vm.sh`.
- Decide on a writable working directory in the guest. The first candidate is `/data/spoton`; if that does not work, use `/tmp/spoton`. Record the result in this section.

**PX4 SIH**
- Checked on 2026-12-03: the PX4 documentation presents a `.deb`, but **GitHub Releases does not have it**.
- **Method A (default): build from source**
  - Pin one tag (for example `v1.18.0`).
  - Install the dependencies with `Tools/setup/ubuntu.sh`. It needs sudo, so get the user's approval.
  - Run it with `make px4_sitl_sih sihsim_quadx`. It runs headless.
- **Method B: the Docker image `px4io/px4-sitl`** (usage VERIFY)
- **Method C: `.deb`**
  - Download PX4 CI's Actions artifact (`px4-sitl-debs-sih-<distro>-amd64`) with `gh run download`. It needs a GitHub login, and it disappears after its retention period.
  - Or build it yourself after a source build: `cd build/px4_sitl_sih && cpack -G DEB`.
  - Install with `sudo apt install ./px4_*.deb` and run with `PX4_SIM_MODEL=sihsim_quadx px4` (`-d` daemon, `-i N` instance).
- Set the home position with `PX4_HOME_LAT/LON/ALT` (the SIH parameters `SIH_LOC_LAT0/LON0/H0`). The wind is `SIH_WIND_N/E` (m/s).
- **Fix `PX4_SIM_SPEED_FACTOR` at 1**, because QNX runs in real time.

**Host Python**
- Install these in `host/.venv`:
  - `pymavlink`, `numpy`, `opencv-python`, `pyyaml`
  - `rerun-sdk`, `matplotlib`, `pytest`, `ruff`
  - (SHOULD) the CUDA build of `torch`/`torchvision`
- **MAVSDK warning:** since 4.0 (2026-09), `pip install mavsdk` installs a native binding with a different API (see the migration guide).
  - To keep the familiar asyncio API (`System().connect`, `offboard.set_position_velocity_ned`), pin `mavsdk<4` or use `mavsdk-grpc` (`from mavsdk_grpc import System`).
  - Pick one and pin it in the requirements.

**M0 gate evidence (6 items)**
1. The output of a hello program built with `qcc -Vgcc_ntox86_64` and run in the guest
2. The guest's `uname -a` and `pidin info` output (version, CPU count)
3. `ping` and `ssh` between host and guest succeed
4. The PX4 SIH start-up log, and the log of a MAVSDK script that takes off, hovers at 3 m and lands
5. `nvidia-smi` output, and the result of `python -c "import torch; print(torch.cuda.is_available())"` (if torch is installed)
6. The repository skeleton, `LICENSE` (MIT), `.gitignore`, `config/spoton.yaml` (§14)
   - `.gitignore` comes with the kit (QNX SDP, VM images, the venv, large data, `.dupcheck/`). Add only the entries you need.

### 4.1 bridge (QNX, MUST)
A process dedicated to network I/O. It has three threads; their priorities are set in §14 `sched`.

**`tel_rx`** (SCHED_FIFO, `tel_prio`)
- Parses MAVLink v2 on UDP `:14550`.
  - Use the `common` dialect of `mavlink/c_library_v2`. It is a header-only library, so put it in `third_party/`, check its licence and state it in the README.
- Messages received:
  - `HEARTBEAT` (0)
  - `ATTITUDE` (30): yaw and so on
  - `LOCAL_POSITION_NED` (32): `time_boot_ms`, x, y, z, vx, vy, vz
  - `TIMESYNC` (111): the time `ts1` (ns) that PX4 stamps at the moment of sending. It is used for clock alignment (§6.4).
- At start-up and every 5 seconds after that, request the message rates with `COMMAND_LONG(MAV_CMD_SET_MESSAGE_INTERVAL)` (§14 `px4.rates_hz`).
  - param1 is the message ID and param2 the interval (µs). param3, param4 and param7 must be 0 or NaN.
  - PX4 changes the rate only on the link that sent the request (checked in the source).
  - `LOCAL_POSITION_NED` is sent only when EKF2 publishes, so its maximum is about 100 Hz.
- Send `HEARTBEAT` at 1 Hz. The type is `MAV_TYPE_ONBOARD_CONTROLLER`; the component ID is a config value.
- **Clock offset estimate** (§6.4, `qnx/common/clocksync.c`): for each `TIMESYNC` from PX4 (`tc1 == 0`), feed `o = t_rx_qnx_ns − ts1` in as an observation.
  - In each 1 s block, keep the least-delayed observation, up to 64 of them. Fit a drift slope to that floor and output the offset for the current time.
  - If no `TIMESYNC` arrives for more than 2 s, use the `time_boot_ms` of `LOCAL_POSITION_NED` as the observation and write that fact to the log.
  - It is shared through atomic variables.
- The parsed telemetry is sent to spraysched with `MsgSend` as a `TEL` IPC message.

**`det_rx`** (SCHED_SPORADIC, SHOULD; in the MUST stage start with low-priority FIFO)
- Receives SPOT messages (DET, HB, CMD) on UDP `:15100`.
- Validates magic, version and length, and passes them on with `MsgSend`. A bad packet is counted and dropped.
- The sporadic budget keeps a detection flood (§8, item 6) from starving the telemetry path.

**`out_tx`** (low priority)
- Reads `/dev/boom/events` (SHOULD: a blocking read; MUST fallback: 5 ms polling).
- Fills `px4_us_est` into the edge records and sends them to the host `:15000` in batches as `SPOT EDGE`.
- Every 100 ms, sends `GET_STATUS` to spraysched and transmits the reply as `SPOT STATUS`.

**Connections and configuration**
- If the connection to spraysched or boom is lost, reconnect every 100 ms (retry `name_open`).
- The configuration is read from `spoton.conf` (key=value) in the guest. The deployment script generates this file from `config/spoton.yaml`, so that C never has to parse YAML.

### 4.2 spraysched (QNX, MUST)
It decides when to spray and carries it out. **One executor thread owns** all the planning state, so there are no locks.

**Channel**
- Register the name with `name_attach(..., "spoton/sched", ...)`.
- Use message types larger than `_IO_MAX`.
- Also handle the `_IO_CONNECT` that `name_open` sends and the system pulses (the standard name_attach server pattern).

**`rx` thread** (inherits the sender's priority; this is the basic behaviour of QNX message passing)
- `TEL`:
  - Update the seqlock snapshot: `p`, `v`, `yaw`, `t_sample_qnx_ns` (= PX4 time + offset), `t_rx_qnx_ns`, `seq`.
- `DET`:
  - Put the detections into an SPSC ring (size 1024, C11 atomics, acquire/release).
  - If the ring is full, increase `det_dropped`.
- `HB`: update `hb_last_ns` and `frames_done`.
- `CMD`:
  - `START_RUN(run_id)`: reset the windows and counters.
  - `STOP_RUN`: turn everything off.
  - `SET_FALLBACK(stop|blanket)`
  - `ALL_OFF`
- `GET_STATUS`: reply with the status struct.

**`exec` thread** (SCHED_FIFO, `exec_prio`)
- Set-up: create a pulse timer of period `tick_ms` with `timer_create(CLOCK_MONOTONIC, SIGEV_PULSE)` and loop on `MsgReceivePulse`.
  - The default tick of QNX 8.0 is 1 ms (checked in the documentation).
  - In 8.0 `ClockPeriod()` is read-only; the tick can be changed only with `procnto -C`. We do not change it.
- Order within each tick:
  1. Read `now`. If it is more than one tick later than scheduled, increase `overruns`. This value is used only as a self-diagnostic counter.
  2. Take at most 64 entries from the SPSC ring and call `plan_add_detection()` for each, to bound the tick time.
  3. Read the snapshot (seqlock retry).
  4. Make the safety decision (§8).
  5. For each of banks 0..2, call `plan_step()` to get the wanted nozzle mask.
  6. Send `BOOM_DEVCTL_SET` only for banks that changed. If nothing changed, send `KEEPALIVE`.
  7. If `devctl` fails, mark `boom_down` and retry opening every 10 ms. When it opens again, re-apply the current masks.
- On this path there is no dynamic allocation, no blocking I/O and no log output. Logging is done through counters or a ring.

**`plan.c` / `plan.h`** (pure C11, no OS headers)
- It is unit-tested with host gcc. It is also built as `libspotplan.so` for offline simulation (SHOULD).

  ```c
  void plan_init(plan_t *pl, const plan_cfg_t *cfg);
  void plan_reset(plan_t *pl);
  int  plan_add_detection(plan_t *pl, const plan_det_t *d, const plan_state_t *s, int64_t now_ns);
  void plan_step(plan_t *pl, int bank, const plan_state_t *s, int64_t now_ns, plan_out_t *out);
  void plan_force_off(plan_t *pl, int bank, int cause, plan_out_t *out);
  ```
- The data is a window array (fixed size `max_windows_per_nozzle`) for each bank × nozzle, sorted by `s_open`.
- The values each window holds:
  - `id`, `u` (unit vector of the travel direction), `s_open`, `s_close`, `state{PENDING, OPEN, DONE}`
  - For `time` mode only: `t_on`, `t_off`

### 4.3 boom resource manager (QNX, MUST)
The driver of the virtual valve banks. Build it with the same structure as a GPIO driver on real equipment.

**Paths**
- `/dev/boom/ctl`: the devctl API
- `/dev/boom/0` … `/dev/boom/3`: a text interface per nozzle of bank 0
  - Open a nozzle with `echo 1 > /dev/boom/2` and read the state with `cat`. The cause is recorded as `MANUAL`.
  - It is for demos and debugging.
- `/dev/boom/events`: the stream of edge records (binary)
  - SHOULD: when there is no data, delay the reply so the reader blocks (`_RESMGR_NOREPLY`, reply later). Handle `_IO_UNBLOCK` and close as well.
  - MUST fallback: return `EAGAIN` when `O_NONBLOCK` is set.

**Virtual hardware registers**
- Put `uint32_t out[BANKS]` in `shm_open("/spoton_boom_hw")`.
- The values survive a driver crash. The aim is to behave like real registers.
- When the driver starts and finds bits that are on, it turns them off and records an edge with `cause=RESTART`.

**devctl** (`qnx/common/boom_api.h`)

```c
#define BOOM_MAX_BANKS   3
#define BOOM_MAX_NOZZLES 8
typedef struct { uint32_t window_id; float planned_s_m, u_n, u_e; } boom_tag_t;
typedef struct {
    uint8_t  bank, cause; uint16_t reserved;
    uint32_t set_mask, clr_mask;                 /* bits to turn on / off */
    boom_tag_t tag[BOOM_MAX_NOZZLES];            /* copied into edge records */
} boom_set_t;
typedef struct {
    uint32_t out[BOOM_MAX_BANKS];
    uint32_t edges_total, edge_overruns, watchdog_trips, restarts;
} boom_state_t;
#define BOOM_DEVCTL_SET       __DIOTF(_DCMD_MISC, 0x01, boom_set_t)
#define BOOM_DEVCTL_KEEPALIVE __DION (_DCMD_MISC, 0x02)
#define BOOM_DEVCTL_ALL_OFF   __DIOT (_DCMD_MISC, 0x03, uint32_t)   /* cause */
#define BOOM_DEVCTL_GET       __DIOF (_DCMD_MISC, 0x04, boom_state_t)
```

**Edge record**

```c
typedef struct {
    uint64_t qnx_ns;            /* CLOCK_MONOTONIC right after the register write */
    uint32_t window_id;
    float    planned_s_m, u_n, u_e;
    uint8_t  bank, nozzle, state, cause;
} boom_edge_t;
```
- The ring holds 4096 records. When it overflows, the oldest are overwritten and `edge_overruns` is increased.

**Watchdog (dead-man)**
- A 10 ms periodic timer pulse runs the check.
- If a nozzle is on and neither SET nor KEEPALIVE has arrived for `watchdog_ms` (50), turn everything off (`cause=WATCHDOG`).
- It covers the case where the scheduler is alive but silent (stopped, or getting no CPU).

**When the controlling process disappears (added in 0.4)**
- When the client that sent SET or KEEPALIVE closes its connection to `/dev/boom/ctl` (including exit or being killed), turn everything off at once in `io_close_ocb()` (`cause=CTRL_GONE`). Do not wait for the timeout.
- Reason: if a dead scheduler is restarted within `watchdog_ms`, the new scheduler's KEEPALIVE holds off the watchdog, yet the new scheduler does not know about the valves the old one opened.

**Permissions (SHOULD)**
- Start as root, attach all the paths and create the shm, then drop to non-root. `resmgr_attach` needs `PROCMGR_AID_PATHSPACE`.
- The pattern checked in the documentation on 2026-12-03:
  - While still root, first allow the abilities that the non-root user needs, then drop privileges.
  - `setuid()` itself needs `PROCMGR_AID_SETUID`, so do not take away root's abilities before it.
  ```c
  procmgr_ability(0,
      PROCMGR_ADN_NONROOT | PROCMGR_AOP_ALLOW | PROCMGR_AID_PATHSPACE,  /* only if paths are attached after the drop */
      PROCMGR_ADN_NONROOT | PROCMGR_AOP_ALLOW | PROCMGR_AID_PRIORITY,   /* only if a priority above 63 is used */
      PROCMGR_AID_EOL);
  setgid(gid); setuid(uid);
  ```
- Priority range:
  - 1–63 is open to ordinary processes.
  - 64–253 needs `PROCMGR_AID_PRIORITY`.
  - All the defaults in §14 are 63 or lower.
- spraysched and bridge also drop their privileges themselves right after they start, with the `-U uid:gid` option. This gives the same result when SLM does not switch users.
- Path permissions:
  - `ctl` and the nozzle files: 0660, group `spray`
  - `events`: 0640, group `spraylog`
  - spraysched belongs only to `spray`, bridge only to `spraylog`.
- Demo: running `echo 1 > /dev/boom/0` as the bridge account must give `Permission denied`.
- COULD: apply a type-based policy with QNX 8.0 secpol.

### 4.4 SLM configuration (QNX, SHOULD; M4)
- In `qnx/slm/spoton-slm.xml`, set the start order: `boom` → wait until `/dev/boom/ctl` exists → `spraysched` → `bridge`.
- **Restart** (checked in the documentation on 2026-12-03):
  - SLM restarts a component that exits abnormally.
  - The per-component setting is `<SLM:repair [backoff="seconds"]>restart</SLM:repair>`. The value is one of `default|none|stop|restart`. There is no element called `SLM:restart`.
  - For ordering and waiting, use `<SLM:depend>`, `<SLM:waitfor wait="pathname">/dev/boom/ctl</SLM:waitfor>` and `<SLM:stop>`.
- **Restart limit:** the defaults of `slm` are `-r restart` and `-R 2/min`.
  - For experiments that kill a process many times, such as E6 and E8, leave a gap between runs or adjust the limit.
  - Check the exact meaning of the options in the documentation again.
- If fast recovery is needed, set `backoff` to the minimum. Measure the time a restart takes from the edge log and report it as it is.
- If something does not work with SLM, replace it with `qnx/tools/spotsup.c`. It is a supervisor with a `posix_spawn` + `waitpid` loop and a back-off. In that case, say so truthfully in the README.
- Start at boot is put into the image in M5. Before that, start `slm` or the scripts over ssh.

### 4.5 QNX tools
- `cpuhog -n <threads> -p <prio> -d <sec>`: starts threads that spin under FIFO at the given priority. **A time limit is mandatory**: the default is 20 s and the maximum 60 s.
- `boomctl state|alloff|events`: show the state, turn everything off, print edges live.
- `spotsup`: a replacement for SLM (§4.4). Build it only when needed.

### 4.6 Host: PX4 SIH and the flight (`mission.py`, MUST)
- Start PX4 with `scripts/px4_sih.sh` (it branches on how PX4 was installed; the log is `logs/px4.log`).
- Connect to the API link with MAVSDK-Python (see the version warning in §4.0) at `udpin://0.0.0.0:14540`. `udp://` is deprecated.
- Flight procedure:
  1. Wait for health (global position, home, ready to arm).
  2. Arm → take off to `alt_m` → start offboard.
  3. For each lane, repeat:
     - In a straight run-in of `run_in_m` before the field, let the speed settle.
     - Fly straight in the lane direction (north or south), at the speed of the profile.
     - After the field, slow down, move to the next lane and turn the yaw.
     - Send setpoints at 50 Hz, using a position carrot together with a velocity feed-forward (`set_position_velocity_ned`, existence checked). Keep the yaw along the direction of travel.
  4. At the end: hold → land → disarm.
- Profiles (§14 `mission.profiles`):
  - `const3`, `const5`, `const7`
  - `step7to3`, `step3to7`: change the speed in the middle of a lane.
  - `ramp3to7`
  - (COULD) `gust`: use the SIH wind parameters `SIH_WIND_N/E`.

### 4.7 Host: `mav_relay.py` (MUST)
- Bind to host UDP `:14550`. The GCS link of PX4 SITL (local 18570) sends to `127.0.0.1:14550` as soon as it starts (checked in the source).
- If the source is `127.0.0.1:18570`, the data came from PX4. Forward it to three places: guest `:14550`, `127.0.0.1:14600` (recorder) and `127.0.0.1:14601` (perception).
- A datagram from any other source (the guest, the tees) is passed to PX4 at `127.0.0.1:18570` **from the same socket**.
  - PX4 takes the first sender as its peer. Since v1.18 the peer must be silent for 3 seconds before PX4 switches to another sender.
  - If the same socket is used, the sending address equals the default peer (`127.0.0.1:14550`), so there is no problem.
  - Do not start QGC at the same time, because 14550 would collide.
- The recorder's request for the ground-truth stream (§6.5) also reaches PX4 along this path.
- Fault-injection options: `--drop-to-guest-at <s> --drop-ms <ms>` (cut only the telemetry going to the guest), `--delay-ms <ms>`.
- This relay does not parse MAVLink. The QNX side parses it, to imitate real equipment where the QNX board is attached directly to the flight controller.

### 4.8 Host: field generator (`field.py`, MUST)
- The same seed gives the same result. The output goes to `data/fields/<name>/`:
  - `ortho.png`: RGB, `px_m` = 0.005 m/px
  - `truth.json`: the id, n, e, r and kind of each weed and crop, the field boundary, px_m, the origin
  - `meta.yaml`
- Layout:
  - The field is N∈[20,100] m, E∈[−3,3] m. There are three lanes, each 2 m wide.
  - A border of 8 m more is rendered so that the camera can look ahead.
  - Crops: rows along N, with a row spacing of 0.5 m.
  - Weeds: a clustered Poisson distribution; density and size are in the config.
- Rendering:
  - The soil texture is made from procedural noise.
  - Crops have narrow leaves and a dark green colour.
  - Weeds have broad leaves and a light green colour.
  - With `weed_style: easy`, HSV can tell them apart. With `hard`, the colours overlap and an NN detector is needed.
- Outside the orthographic map, fill with plain soil colour.
- Memory: a 96 m × 22 m field at 5 mm/px is about 250 million bytes (RGB). If this is too much, set `px_m` to 0.01 and lower the camera resolution.

### 4.9 Host: camera (`camera.py`, MUST)
- A 2.5D "virtual oblique camera".
  - The ground footprint is `footprint_m` (3.2 m × 3.2 m). Its centre is `ahead_m` (3.5 m) in front of the vehicle and rotated by the yaw.
  - It is cut out of the orthographic map with `cv2.warpAffine`. There is no perspective distortion (stated in the README as a simplification).
- **Render with the true position; transform coordinates with the estimated position.**
  - The frame is rendered with the ground-truth pose (§6.5).
  - The estimated pose at the same time (LOCAL_POSITION_NED + ATTITUDE, interpolated) is attached to the frame and used for the later coordinate transform.
  - If there is no ground-truth stream, both use the estimate; state this in the README.
- `fps` 30, 640×640. Motion blur and noise are optional.
- **Check the look-ahead distance (record it in the log):**
  - The distance at which a weed first becomes visible is `ahead_m + footprint_along/2` = 5.1 m.
  - The look-ahead distance needed is `v·(lag_open_s + drift_tau_s) + v·det_latency + margin`.
  - At 7 m/s, 0.18 s and 60 ms it is about 1.8 m, which is enough.

### 4.10 Host: perception (`perception.py`, MUST)
- Receives the pose from the tee `:14601`, then camera → detector → world-coordinate transform → sends `SPOT DET` to the guest.
  - At most 32 per message, grouped per frame.
- Sends `SPOT HB` at 10 Hz. Because this is a **separate process**, a detector fault can be shown directly with `kill -9`.
- `detector_hsv.py` (MUST): HSV threshold → morphology → connected components → centre and equivalent radius → conversion to metres.
- `detector_nn.py` (SHOULD/COULD):
  - Use torchvision `ssdlite320_mobilenet_v3_large` or `fasterrcnn_mobilenet_v3_large_fpn`.
  - Fine-tune on synthetic frames made by the field generator (classes: weed, crop). The training script is `host/train_nn.py`.
  - Report precision and recall on a field with a different seed.
  - Do not commit large weight files; put them in a GitHub Release.
  - Do not use ultralytics, because it is AGPL.
- (SHOULD) Merge duplicate detections of the same weed when they are within 5 cm of each other inside 0.5 s, to reduce the message volume. The QNX side also tolerates duplicates by merging intervals.
- Record the camera images and detection boxes in Rerun.

### 4.11 Host: recording, evaluation, visualisation (MUST)
**`recorder.py`**
- Records the ground-truth and estimated trajectory from the tee `:14600` and the EDGE and STATUS messages from `:15000` into `experiments/runs/<run_id>/`:
  - `truth.csv`, `est.csv`, `edges.csv`, `status.csv`
  - `det.csv` (written separately by perception)
  - `run.yaml`: the config snapshot, the git commit, the profile, the seed
- Opens a live Rerun view:
  - The field orthographic image, weed and crop points, the trajectory, the camera footprint
  - Spray strips per bank (fixed colours: full = green, distance = orange, time = red)
  - Text for the mode and the failsafe
- Saves a `.rrd` for use in video editing.

**`evaluator.py`**: the plant model (§14 `plant`; it may differ from the planner's assumed values)
1. For each bank and nozzle, build the commanded ON intervals `[t_on_cmd, t_off_cmd]`. The times are `px4_us_est`.
2. The effective interval is `[t_on_cmd + lag_open + ε1, t_off_cmd + lag_close + ε2]`, with ε ~ N(0, jitter), fixed by the seed.
3. During the effective interval, compute the landing point every 1 ms: `l(t) = p_k(t) + v(t)·drift_tau`. `p_k` is the nozzle position computed from the ground-truth trajectory.
   - Rasterise a strip of width `band_m` onto a 1 cm grid.
4. Compute the metrics (§10.2) and write them to `metrics.json`.
5. Compute the perception error separately: match detections to ground truth and get the centre error, recall and precision.
   - This is what lets us explain a missed hit as a **perception error** or a **timing error**.

**`report.py`**: collects several runs and makes tables (Markdown) and figures (PNG).

## 5. Messages and ports

| Flow | Format | Sender → receiver | Port |
|---|---|---|---|
| PX4 GCS link | MAVLink v2 | PX4 (local 18570) ↔ mav_relay | host 14550 |
| PX4 API link | MAVLink v2 | PX4 (local 14580) ↔ mission.py | host 14540 |
| relay → QNX | raw MAVLink | mav_relay → bridge.tel_rx | guest 14550 |
| relay tee | raw MAVLink | mav_relay → recorder / perception | 127.0.0.1:14600 / 14601 |
| DET, HB, CMD | SPOT | perception, scripts → bridge.det_rx | guest 15100 |
| EDGE, STATUS | SPOT | bridge.out_tx → recorder | host 15000 |

**SPOT format**
- Little-endian, packed (`#pragma pack(push,1)`). Python uses `'<'` of `struct`.
- Change `qnx/common/spoton_proto.h` and `host/spoton/proto.py` together.
- `tests/test_proto.py` compares the `sizeof` printed by `tests/proto_sizes.c` (host gcc) with `struct.calcsize`.

```c
#define SPOT_MAGIC   0x544F5053u   /* "SPOT" */
#define SPOT_VERSION 1
enum { SPOT_DET = 1, SPOT_HB = 2, SPOT_CMD = 3, SPOT_EDGE = 4, SPOT_STATUS = 5 };

typedef struct { uint32_t magic; uint16_t version, type; uint32_t seq, run_id; } spot_hdr_t;   /* 16 B */

/* DET = hdr + batch + count * det */
typedef struct { uint64_t capture_px4_us; uint32_t frame_id; uint16_t count, flags; } spot_det_batch_t;
typedef struct { float n_m, e_m, radius_m, conf; uint32_t det_id; uint16_t cls, reserved; } spot_det_t; /* cls 1 weed, 2 crop */
#define SPOT_DET_MAX 32

typedef struct { uint64_t host_ns; uint32_t frames_done, flags; } spot_hb_t;           /* flags bit0 detector ok */

typedef struct { uint16_t op, arg16; uint32_t arg32; float argf; } spot_cmd_t;
enum { CMD_START_RUN = 1, CMD_STOP_RUN = 2, CMD_SET_FALLBACK = 3, CMD_ALL_OFF = 4 };

/* EDGE = hdr + uint16 count + uint16 pad + count * edge */
typedef struct {
    uint64_t qnx_ns, px4_us_est;
    uint32_t window_id;
    float    planned_s_m, u_n, u_e;
    uint8_t  bank, nozzle, state, cause;
} spot_edge_t;
enum { CAUSE_PLAN = 0, CAUSE_TEL_STALE = 1, CAUSE_DET_STALE = 2, CAUSE_WATCHDOG = 3,
       CAUSE_MANUAL = 4, CAUSE_RESTART = 5, CAUSE_BLANKET = 6, CAUSE_STOP = 7, CAUSE_SLOW = 8,
       CAUSE_CTRL_GONE = 9 };

typedef struct {
    uint64_t qnx_ns; int64_t offset_ns;
    uint32_t ticks, overruns, tel_rx, det_rx, det_bad, det_dropped;
    uint32_t windows_active, windows_late, windows_missed, boom_restarts, boom_down_ms;
    float    tel_age_ms, hb_age_ms, v_mps, lookahead_need_m;
    uint8_t  failsafe;   /* 0 none, 1 TEL_STALE, 2 DET_STALE, 3 BOOM_DOWN */
    uint8_t  fallback;   /* 0 stop, 1 blanket */
    uint8_t  advisory;   /* bit0 overspeed, bit1 lookahead short */
    uint8_t  reserved;
} spot_status_t;
```

**Expected sizes (packed, bytes)**
- These values were checked by compiling the definitions above on 2026-12-03. Use them as the reference values of the test.
- hdr 16, det_batch 16, det 24, hb 16, cmd 12, edge 36, status 80
- Python format examples: edge `'<QQI3f4B'`, status `'<Qq11I4f4B'`

The QNX-internal IPC (`qnx/common/spoton_ipc.h`) is also defined.
- Types: `IPC_TEL`, `IPC_DET`, `IPC_HB`, `IPC_CMD`, `IPC_GET_STATUS`. All are numbered from `_IO_MAX + 1`.
- The payloads reuse the SPOT structs, except that `IPC_TEL` uses `{t_sample_px4_us, t_rx_qnx_ns, offset_ns, n, e, d, vn, ve, vd, yaw}`.

## 6. Coordinates, units, time

### 6.1 World coordinates
- Use PX4 local NED: x = North, y = East, z = Down, in m. The origin is PX4's local origin.
- The field, the detections and the windows are all expressed in this frame.

### 6.2 Vehicle and boom
- The vehicle uses the FRD frame. The yaw ψ is the value of `ATTITUDE.yaw` (rad): 0 is north, and turning towards the east is positive.
- The boom lies on the vehicle's y axis, and its x position is `x_boom_m` (0.0).
  - The offset of nozzle k is `y_k = (k − (N−1)/2) · spacing_m` (right is positive).
  - With N=4 and 0.5 m spacing it is −0.75, −0.25, +0.25, +0.75.
- Nozzle world position: `p_k = p + R(ψ)·[x_boom, y_k]`
  - `R(ψ) = [[cosψ, −sinψ], [sinψ, cosψ]]`
  - Check: at ψ=90° (flying east), the right vector `(0,1)` becomes `(−1,0)`, that is south. Correct.

### 6.3 Along-track coordinate
- `u` is the unit vector of the direction of travel. If `|v| ≥ v_min` use the direction of v; otherwise use `(cosψ, sinψ)`.
- `w = (−u_e, u_n)` is to the right of the direction of travel.
- `s(x) = x·u` is the absolute projected distance (m). A window is stored as an interval of this s.

### 6.4 Time
- **PX4 time**: µs since boot. It is `time_boot_ms`×1000, or `HIL_STATE_QUATERNION.time_usec` (the PX4 boot clock, checked in the source).
- **QNX time**: `CLOCK_MONOTONIC`, ns (int64). All time in the QNX code is measured with this.
- **Host time**: `CLOCK_MONOTONIC_RAW` (`host/spoton/hostclock.py`). Every host timestamp that enters a result (the recorder's receive time) is taken with it. `CLOCK_MONOTONIC`, which the time service adjusts, and the wall clock are not used for measurement (change history 0.5).
- **Conversion**: `offset_ns` is the floor of the observations `o = t_rx_qnx_ns − t_src`. `o = offset + transport delay + age of the stamp when the message left`, and the last two cannot be negative. The implementation is `qnx/common/clocksync.c`; the unit test is `tests/test_clocksync.c` (change history 0.6).
  - The observations come from PX4's `TIMESYNC` (message 111). PX4 stamps `ts1` (ns) at the moment of sending, so its age is 0. It is not in the default stream, so bridge and recorder request it at 20 Hz (`px4.rates_hz.TIMESYNC`).
  - The `time_boot_ms` of `LOCAL_POSITION_NED` is the time of the sample. A message often leaves carrying a sample one step (4 ms) old (change history 0.6), so it is not used as an observation while `TIMESYNC` is arriving. It is used only when `TIMESYNC` has been missing for more than 2 s, and during that time the drift slope is not learned anew.
  - The floor is a line, not a constant (the two clocks drift apart at a constant rate). In each 1 s block, keep the least-delayed observation, up to 64 of them. The slope comes from the lower convex hull of those points and is refined by least squares over the blocks within 1 ms of the floor. The offset is the lowest remembered value, moved to the current time along that slope.
    - Fit the slope only when at least 5 blocks span at least 8 s, and limit it to ±0.1 %.
    - The long memory is deliberate. If the link slows for a while, the earlier blocks still hold the floor.
    - It has a price. If the source clock suddenly falls behind, all the observations grow at once, which cannot be told apart from a slowing link. The old offset is used until the earlier blocks leave the memory (64 s). This does not happen with a clock driven by a crystal oscillator; it did happen with the simulation clock (change history 0.9). The post-flight check looks at this interval.
  - If an observation departs from the floor by more than 0.5 s (a PX4 restart), start again from scratch.
  - Sample time: `t_sample_qnx = time_boot_ms·1e6 + offset_ns`
  - PX4 time of an edge: `px4_us_est = (qnx_ns − offset_ns)/1000`
  - The remaining error is the minimum one-way delay (sub-ms) and the 1 ms truncation of `time_boot_ms`.
- The offset estimate is sent continuously in STATUS and recorded by the recorder.

### 6.5 Ground-truth trajectory (the evaluation reference)
- First choice: `HIL_STATE_QUATERNION` (checked in the source on 2026-12-03).
  - SIH publishes four ground-truth topics (attitude, angular velocity, local and global position) at every step, and this stream reads and sends those values.
  - Fields: `time_usec` (PX4 boot µs), `lat`/`lon` (1e7 deg, about 1 cm), `alt` (mm), velocity (cm/s).
  - Do not use the acceleration fields, because PX4 fills them in a unit (m/s²) that differs from the MAVLink specification.
  - By default it goes out only on the SIH visualisation link (`127.0.0.1:19410`), at 25 Hz.
    - The recorder asks for 50 Hz with `SET_MESSAGE_INTERVAL` on the GCS link, through the relay.
    - The alternative is to receive it directly on 19410.
  - Convert lat/lon/alt to NED with a flat-plane approximation around the estimator's local origin (`GPS_GLOBAL_ORIGIN`) (change history 0.7).
    - PX4 sends this message only when the origin changes and when asked. `mavio.TeeLink` asks with `MAV_CMD_REQUEST_MESSAGE` every second until it receives the origin.
    - Do not use `HOME_POSITION`. PX4's first home is the raw GPS value from before the estimator fixed its origin, so an origin computed backwards from it is off by the GPS error of that moment (a few cm). A process that starts a little later sees a different home.
    - Two host processes use the ground truth. Perception draws the camera frames with the ground-truth pose, and the recorder writes `truth.csv`. If their origins differed, the weeds the camera showed and the weeds the evaluator looks for would be at different positions.
    - **Post-flight check** (`evaluator.truth_frame`, `framecheck`): detection coordinates are computed from the estimated pose, so `reported weed − real weed = estimate − truth` must hold. What remains after averaging over the whole flight is the coordinate-frame difference between the two processes. If it exceeds 1.5 cm in either north or east, discard the flight and fly it again (with fewer than 20 detections, no judgement is made).
  - In a hover segment, the recorder writes the difference between the ground truth and `LOCAL_POSITION_NED` to `recorder.json`.
- Second choice: without a ground-truth stream, use `LOCAL_POSITION_NED` as a substitute for ground truth and state this in the README.

### 6.6 Units
- The host uses SI units (m, s, m/s).
- QNX handles time as int64 ns and position as float m. Over a range of 100 m the float resolution is a few µm, which is enough.
- Config keys carry a unit suffix (`_m`, `_s`, `_ms`, `_mps`).

## 7. Spray timing algorithm

### 7.1 Detection → window (`plan_add_detection`, common to the three modes)
For every detection d (centre c, radius r) with `cls == weed` and `conf ≥ conf_min`, do the following.
1. Get `u`, `w` and the vehicle position `p` from the current snapshot. If `|v| < v_min`, ignore it.
2. The weed's lateral position is `lat = (c − p)·w`, and the lateral position of nozzle k is `lat_k = (R(ψ)[x_boom, y_k])·w`.
3. If the strip of nozzle k, `[lat_k − band_m/2, lat_k + band_m/2]`, overlaps `[lat − r − margin_m, lat + r + margin_m]`, make a window for that nozzle. A margin is kept at the sides as well as along the track. If the weed lies on a boundary, or ends within `margin_m` of one, make windows for both nozzles.
4. The window is `[c·u − r − margin_m, c·u + r + margin_m]`, and `u` is stored in the window.
5. Merge windows of the same nozzle that overlap or are less than `gap_merge_m` apart. If the window is already OPEN, only extend `s_close`.
   - If a finished (DONE) window covers the weed's own extent `[c·u − r, c·u + r]`, treat it as already sprayed and ignore the detection. The difference that arises when the same weed is reported again is smaller than the margin. If it overlaps only in part, make a separate window.
   - A finished window stands for one stretch of that pass. Delete it when the direction of travel differs by more than `heading_tol_deg` (§7.2). If it were kept, in the lane after the next, flown in the same direction, it would swallow another weed with the same along-track coordinate as "already sprayed".
6. Handle the late cases (against the current landing prediction `s_land`):
   - If `s_land ≥ s_close`, drop the window and increase `windows_missed`.
   - If `s_land ≥ s_open`, open at once and increase `windows_late`.
7. `time` mode computes `t_on` and `t_off` at this point (§7.3).

### 7.2 Landing prediction (`full` mode, SpotOn)
At tick time t, compute:
- `Δ = clamp(t − t_sample_qnx, 0, extrap_max_s)`
- `p̂ = p + v·Δ`. (COULD) add a low-pass-filtered acceleration term `½·a·Δ²`.
- `p̂_k = p̂ + R(ψ)[x_boom, y_k]`
- The landing point if commanded now:
  - To open: `l_on = p̂_k + v·(lag_open_s + drift_tau_s)`
  - To close: `l_off = p̂_k + v·(lag_close_s + drift_tau_s)`
- **Fire on the nearest tick:**
  - With `s_on = l_on·u_w`, open if `s_on + (v·u_w)·tick/2 ≥ s_open`.
  - Closing uses `s_close` in the same way.
- Keep `min_on_s` and `min_off_s`. If a nozzle would have to open again before the minimum off time, merge the windows.
- If `|v| < v_min`, do not open. A nozzle that is open closes after `min_on_s` (cause `SLOW`).
- If the direction of travel differs from the window's `u` by more than `heading_tol_deg`, do not execute the window, and drop it after 2 s (a turn). A finished window is deleted on the tick where the direction changes.

### 7.3 Comparison modes (shadow banks)
| bank | mode | trigger | expected weakness |
|---|---|---|---|
| 0 | `full` | §7.2 (by distance, look-ahead computed from the live speed, extrapolation) | none (the goal) |
| 1 | `distance` | By distance. Uses the last sample position without extrapolation, and a fixed look-ahead `v_nom·(lag+drift)` | If `v ≠ v_nom`, off by `\|v−v_nom\|·(lag+drift)`. Late by the age of the sample |
| 2 | `time` | Computes `t_on = t_c + (s_open − s_k(t_c) − v_c·(lag_open+drift))/v_c` from the speed `v_c` at the window creation time t_c, and fires when the time comes | Wrong if the speed changes after detection |

- The three modes share the same windows (geometry) and differ only in the trigger. This makes the comparison paired within the same flight.
- The `time` mode stands for the common "distance from camera to nozzle ÷ speed" method. We do not claim that it equals any particular open-source project. To cite a comparison target, read its source first.
- Expected results (hypotheses; report the measured results as they are):
  - Constant 5 m/s: the three modes are similar. `distance` is late by the age of the sample.
  - Constant 3 and 7 m/s: `distance` is off by a lot.
  - When the speed changes: `time` is off by a lot. `full` stays correct.

### 7.4 Safety override
- The decisions of §8 overwrite the result with `plan_force_off()` or the blanket mask.
- They apply to all banks alike.

### 7.5 Parameters (defaults in §14)
| key | default | meaning and basis |
|---|---|---|
| `tick_ms` | 1 | executor period. At 7 m/s the half-tick quantisation is 3.5 mm |
| `lag_open_s` / `lag_close_s` | 0.060 / 0.040 | valve response. **Assumed values**; replace them if a source is found |
| `drift_tau_s` | 0.12 | horizontal travel before landing = v·τ (= k·t_fall). **Assumed value** |
| `margin_m` | 0.05 | margin around a weed. Before and after the window, and sideways when choosing nozzles |
| `v_nom_mps` | 5.0 | design speed of the `distance` mode |
| `v_min_mps` / `v_max_mps` | 0.5 / 8.0 | below this, no spraying / above this, an overspeed warning |
| `min_on_s` / `min_off_s` | 0.04 / 0.04 | valve protection |
| `gap_merge_m` | 0.10 | window merge gap |
| `tel_timeout_ms` / `hb_timeout_ms` | 100 / 200 | failsafe thresholds |

### 7.6 Unit tests (`tests/test_plan.c`, host gcc, MUST)
1. When flying north with the vehicle at (0,0), a weed at (3.0, +0.30, r=0.05) makes the window [2.90, 3.10] for nozzle 2.
2. A weed on a strip boundary makes windows for two nozzles. So does a weed that ends 3 cm from the neighbouring strip; if it ends 6 cm away there is only one nozzle.
3. Merging of overlapping windows, extension while OPEN, and `min_off` merging work.
4. `full`, constant 7 m/s, 100 Hz samples: when the plant equals the assumed values, the landing error is 0.5 cm or less.
5. `distance`, constant 3 m/s, sample age fixed at 0: the error is `−(5−3) m/s × 0.18 s = −36 cm`. That is, it sprays early (tolerance ±1 cm).
6. `time`, a speed step from 7 to 3: `|error|` is larger than 10 cm. This test checks that the comparison group has not become the same as `full` by mistake.
7. Check that a stale snapshot and `plan_force_off` turn everything off.
8. A window whose direction has changed is not executed, and it is dropped and disappears after 2 s.
9. A finished window belongs to its pass. If a weed sprayed in the same pass is reported again 2 cm off, nothing happens, and a weed that overlaps the sprayed stretch only in part gets a separate window. After turning round in the opposite direction no finished window remains, and in the next pass in the same direction another weed at the same north coordinate under the same nozzle is sprayed just like the first weed.
- The test names and expected values may be changed, but write the reason for the change in the commit message.

## 8. Safety and fault handling

| # | Situation | Detection | Action | Recovery | Reported metric |
|---|---|---|---|---|---|
| 1 | Telemetry lost | `tel_age > tel_timeout_ms` | All banks OFF at once (`TEL_STALE`), no firing | 3 fresh samples in a row | failsafe time, missed windows |
| 2 | Detector stopped | `hb_age > hb_timeout_ms` or `frames_done` stalled | `stop`: no new windows (open windows are finished) / `blanket`: if the speed is high enough, everything ON (`BLANKET`) | HB returns | litres, missed weeds |
| 3 | boom dies | devctl fails | `boom_down`, retry opening every 10 ms, re-apply the masks when it succeeds | SLM restarts boom. Everything OFF at start (`RESTART`) | `boom_down_ms`, time stuck open (computed from the edges) |
| 4a | spraysched dies | boom learns the control connection closed (`io_close_ocb`) | Everything OFF at once (`CTRL_GONE`) | SLM restarts spraysched only. The new spraysched first sends everything OFF (`RESTART`), and bridge sends the run again | time stuck open, missed weeds |
| 4b | spraysched hangs (alive but silent) | boom watchdog (no KEEPALIVE for 50 ms) | Everything OFF (`WATCHDOG`) | When it runs again, it continues the plan after the telemetry is fresh | silence time until switch-off |
| 5 | bridge dies | spraysched detects it as telemetry loss | Same as 1 | SLM restart | Same as 1 |
| 6 | Detection flood | `det_rx` budget used up, socket drops | The telemetry path is not affected (by design) | Automatic | `det_dropped`, hit rate |
| 7 | QNX CPU load | (handled by design) | The executor and telemetry priorities are higher than the load | - | hit rate (compare with E1) |
| 8 | Overspeed / too little look-ahead | `v > v_max` or `lookahead_need > visible distance` | Advisory bit. (COULD) MAVLink `STATUSTEXT` | - | advisory time |
| 9 | Bad packet | magic, version, length | Drop and count | - | `det_bad` |

- **Principle:** whatever fails, the valves close within a fixed time. The only exception is `blanket`, which the user chose explicitly.
- **Invariant (checked by tests):** when not in `blanket`, no valve may be open while the telemetry age exceeds `tel_timeout_ms + 1 tick`.

## 9. List of QNX-specific technologies used (the source of the README's "QNX evidence")
While implementing, fill in the "file: function" of this table with the real names.

| Feature | Where | Why it is used |
|---|---|---|
| Resource manager (`resmgr_attach`, `iofunc_*`, `dispatch_*`) | `qnx/boom/` | Handle valves like files: `echo 1 > /dev/boom/2` |
| Custom devctl | `qnx/boom/` `io_devctl` | Change several nozzles at once and pass tags along |
| Blocking read with a delayed reply | `qnx/boom/` events | Stream the edge log |
| Message passing (`name_attach`/`name_open`, `MsgSend`/`MsgReceive`/`MsgReply`) | `qnx/spraysched/`, `qnx/bridge/` | Synchronous IPC and priority inheritance |
| Pulses and POSIX timers (`SIGEV_PULSE`, `timer_create`, `MsgReceivePulse`) | `qnx/spraysched/` executor, `qnx/boom/` watchdog | 1 ms execution period, dead-man watch |
| `SCHED_FIFO` priorities, `SCHED_SPORADIC` | `qnx/bridge/`, `qnx/spraysched/` | Separation by importance, isolation of floods |
| `procmgr_ability` + setuid (least privilege) | `qnx/boom/` | Non-root driver |
| Path permissions (uid/gid) | `qnx/boom/` attr | Only spraysched can drive the valves |
| SLM | `qnx/slm/spoton-slm.xml` | Ordered start and restart |
| Virtual registers made of shared memory (`shm_open`) | `qnx/boom/` | Output state that survives a restart |
| io-sock UDP | `qnx/bridge/` | Send and receive MAVLink and SPOT |
| (COULD) secpol | `qnx/boom/`, image | Type-based access control |

- Tools such as tracelogger are used only for debugging. Their results (OS latency distributions and so on) are not published.

## 10. Experiments and metrics

### 10.1 Experiment list
- One run flies one field (fixed seed) in three lanes. With preparation and evaluation it takes 2–3 minutes.
- `scripts/run_experiments.py --suite core|faults|all` runs everything automatically to the end.
- The lanes are 1.9 m apart and the boom sprays 2.0 m. Neighbouring passes overlap by 10 cm, and the outer nozzles go 5 cm beyond the edge of the field (`field.e_range_m`, change history 0.7). The overlap covers the amount by which the position estimate moves sideways between two passes.
- A recording that does not pass the test-bench checks (the post-flight PX4 clock check, §6.4, and the ground-truth frame check, §6.5) is moved to `experiments/runs_discarded/` whatever its result, and that run is flown again (at most twice). Its name stays in the summary.

| ID | Condition | Comparison | Repeats |
|---|---|---|---|
| E1 | `const3`, `const5`, `const7` | banks full / distance / time | 3 seeds |
| E2 | `step7to3`, `step3to7` | the three banks | 3 |
| E3 | `ramp3to7` (COULD: `gust`) | the three banks | 3 |
| E4 | QNX `cpuhog` (priority lower than the executor) vs the design comparison (executor lower than the hog) | full | 3 |
| E5 | Detection flood (`detflood.py`, 20,000 messages per second): `det_rx` sporadic vs the design comparison (high FIFO) | full | 3 |
| E6 | `slay boom` in the middle of a pass, at a moment when two nozzles are open | full | 5 |
| E7 | Kill perception in the middle of a pass: fallback `stop` vs `blanket` | full | 3 each |
| E8 | In the middle of a pass, at a moment when two nozzles are open, kill `spraysched` (`kill`) / stop it for 300 ms (`hang`) | full | 5 each |
| E9 | Calibration error: plant `drift_tau` ±30 %, `lag` ±20 ms | full | 1 each |
| E10 | Cut telemetry for 300 ms at the relay | full | 3 |

- The "design comparison" of E4 and E5 is an **ablation of a SpotOn design choice**. It is not an OS performance comparison. Write it that way in the documents too.

### 10.2 Metric definitions (per bank)
- `hit_rate`: the share of weeds of which at least `hit_threshold` (90 %) of the weed disc is covered
- `edge_err_on_cm` / `edge_err_off_cm`: the signed error of the actual landing start/end position against the planned edge position (+ means late)
  - Report the median, the p95 (absolute value) and the mean (bias).
- `liters`, `savings_vs_blanket`
  - The blanket reference is all nozzles kept open the whole time they are over the field.
- `crop_hits`: the number of crop plants with at least 10 % of their area covered. A reference metric.
- `unplanned_spray_m`: the distance sprayed for reasons outside the plan (blanket, stuck open and so on)
- Perception metrics: `det_recall`, `det_precision`, `det_center_err_cm`
- Self-diagnostics (SpotOn's own): `overruns`, `det_dropped`, `failsafe_ms`, `boom_down_ms`, `stuck_open_ms`, `windows_late`, `windows_missed`

### 10.3 Targets (they may be adjusted after the first measurement, but write the reason in `docs/progress`)
- E1: `hit_rate` of `full` at least 0.95 at all speeds, and p95 of `|edge_err|` at most 5 cm
- E2 and E3: `hit_rate` of `full` at least 0.90. Report the results of the comparison modes as measured (even when they differ from expectation).
- E4: the metrics of `full` are within the margin of error of E1
- E8 `hang`: from the last KEEPALIVE to everything off, at most `watchdog_ms` + 10 ms (the design value)
- E8 `kill`: no spray outside the plan (it switches off as soon as the connection closes). Report the number of missed weeds truthfully.
- E6: measure and report the time stuck open and the number of missed weeds (a factual report, with no target value)
- Zero violations of the invariant of §8 in every run

### 10.4 Reporting rules (the licence rule)
- **Allowed:** "SpotOn's executor reported 0 overruns in 21 runs", "full mode hit 97% of weeds at 7 m/s"
- **Forbidden:**
  - Distributions and histograms of OS timers or latency
  - Figures such as "QNX has X µs of jitter"
  - Comparison with Linux
  - Evaluating the performance of QNX middleware

## 11. Milestones (Thu 2026-12-03 → deadline Wed 12-16 04:00 KST)

These apply to every milestone.
- Record the gate evidence in `docs/progress/Mx.md` (the template is `docs/progress/TEMPLATE.md`).
- Commit when the gate is passed.
- Stop and report in Korean.

| M | Period | Goal | Gate evidence |
|---|---|---|---|
| M0 | 12/3–12/4 | Environment (§4.0) | The 6 items of §4.0 |
| M1 | 12/4–12/5 | Data path (see below) | (see below) |
| M2 | 12/5–12/7 | Timing core (see below) | (see below) |
| M3 | 12/7–12/9 | End to end (see below) | (see below) |
| M4 | 12/9–12/11 | Safety and QNX technology (see below) | (see below) |
| M5 | 12/11–12/13 | Finish quality (see below) | (see below) |
| M6 | 12/13–12/15 | Video and submission (see below) | (see below) |

**M1: data path**
- To do:
  - `mav_relay.py`
  - bridge `tel_rx` (MAVLink parsing, rate requests, offset)
  - the skeleton of spraysched (name_attach, receiving TEL/DET)
  - `det_rx` and a Python test sender
  - sending STATUS from `out_tx`
  - decide whether to use the ground-truth stream
- Gate evidence:
  - The guest log shows LOCAL_POSITION_NED arriving at about 100 Hz.
  - Send 100 test DET messages and all 100 are counted.
  - The host receives STATUS.
  - Record the hover deviation between ground truth and estimate as a number.

**M2: timing core**
- To do:
  - `plan.c` and the unit tests of §7.6
  - the boom resource manager (ctl, nozzle files, events, watchdog, shm)
  - the executor (pulse timer)
  - a synthetic scenario (`tests/scenario_const.py`: inject fake weed DET messages during a real flight)
- Gate evidence:
  - All unit tests pass.
  - `boomctl events` prints output in the guest.
  - The edge positions of the scenario agree with the offline computation (`libspotplan.so` or a Python re-implementation) to within 2 cm.

**M3: end to end**
- To do:
  - field, camera, HSV detector, perception
  - profile flights of mission
  - recorder, evaluator, a minimal Rerun view
- Gate evidence:
  - The `metrics.json` of one `const5` run (three banks)
  - `hit_rate` of `full` at least 0.9
  - A Rerun screenshot

**M4: safety and QNX technology**
- To do:
  - SLM (or spotsup)
  - all the failsafes (§8)
  - privilege separation (non-root, uid/gid)
  - `SCHED_SPORADIC`
  - `cpuhog`, `detflood`, the fault scripts
  - run the experiment suite
- Gate evidence:
  - Result JSON and figures of E1–E8
  - Zero invariant violations
  - A `pidin` screen showing thread policies and priorities
  - The log of the permission-denied demo

**M5: finish quality**
- To do:
  - README (§13, complete the QNX evidence table)
  - the architecture figure and result figures
  - polish the Rerun view
  - verify the build from a clean clone
  - (COULD) NN detector, secpol, codelab draft
- Gate evidence:
  - A log of a build and demo following the README steps in a repository freshly cloned into `/tmp`
  - A README link check

**M6: video and submission**
- To do:
  - storyboard and script (§13)
  - recording (OBS), editing, public YouTube upload (the user)
  - write the Devpost entry (the user)
  - a last dupcheck
- Gate evidence:
  - Video length under 3:00
  - Every item of the submission checklist (§13) ticked
  - **Submit by 12/15 22:00 KST**

**Schedule rules**
- Feature freeze: Sun 12/13 12:00. After that, only bug fixes and documents.
- If M2 slips past 12/9, cut in this order: E9/E10 → NN detector → gust → codelab → E5 → secpol.

## 12. Risks and alternatives

| Risk | Sign | Alternative (report to the user before switching) |
|---|---|---|
| Preparing the QNX guest takes more than a day | M0 unfinished by the night of 12/4 | Use QSTI as it is and deploy with scp. Postpone the custom image to M5 |
| Bridge network fails | ping does not work | QEMU user networking + `hostfwd=udp::<hostport>-:<guestport>`. The host seen from the guest is 10.0.2.2. Update the port table |
| PX4 source build or run fails | build or run errors | Docker `px4io/px4-sitl` → the CI artifact `.deb` → **`kinesim.py`**: a kinematic quad model that emits LOCAL_POSITION_NED, ATTITUDE and (if possible) HIL_STATE_QUATERNION at 100 Hz with pymavlink. Leave the QNX code unchanged and say so truthfully in the README |
| No ground-truth stream | HIL_STATE_QUATERNION not received | Use LOCAL_POSITION_NED as a substitute for ground truth and state it |
| Problem parsing MAVLink on QNX | build or parse failure | The relay converts to a compact `SPOT_TEL`. The QNX side gets simpler |
| SLM cannot restart | confirmed by the documentation or an experiment | The `spotsup` supervisor |
| `procmgr_ability` or uid problem | permission errors | Run as root but keep the path permissions, and document it |
| Detector quality | recall < 0.95 | Use `weed_style: easy` + HSV only. Keep NN optional |
| Schedule slip | a gate slips by more than a day | The cut order of §11 |
| A similar project appears | dupcheck | Stress the differences (distance basis + a three-mode comparison + the QNX safety structure). If it is serious, discuss switching to the reserve topic (Unmute) |

## 13. README, video, submission

### 13.1 README outline (English)
1. **SpotOn**: one sentence + a GIF (the Rerun view)
2. **Why**: the problem; give figures only when there is a source
3. **What it does**: the three modes, the failsafes, the experiments
4. **Architecture**: a figure and a table of processes and threads
5. **QNX evidence**: the §9 table with real `file: function` entries
6. **Results**: tables and figures. State that they are assumptions and simulation
7. **Build & run**
   - QNX 8.0 (SDP 8.0)
   - Target: a QEMU/KVM x86_64 guest (how it was made)
   - Toolchain: `qcc -Vgcc_ntox86_64` (the gcc version)
   - Host: the Ubuntu version, the PX4 version + SIH, the Python version
8. **Reproduce the experiments**
9. **Assumptions & limitations**: the valve and fall model, the 2.5D camera, the ground-truth stream
10. **License**: MIT. Check and list the third-party licences (PX4, MAVLink c_library_v2, MAVSDK, Rerun, torchvision) one by one.

### 13.2 Video (under 3:00, target 2:50, English)
| Time | Scene |
|---|---|
| 0:00–0:12 | The problem: a 10 ms error at 7 m/s = 7 cm. A spray that misses the weed |
| 0:12–0:35 | Architecture: host (PX4, camera, GPU) ↔ QNX (bridge, spraysched, /dev/boom) |
| 0:35–1:20 | A real run: three coloured strips in the Rerun view, the speed-change stretch, the metrics |
| 1:20–2:05 | Faults: `slay boom` → SLM restart / perception kill → fallback / `cpuhog` → no change / `echo 1 > /dev/boom/0` permission denied |
| 2:05–2:30 | Result figures (E1–E3, the three modes) |
| 2:30–2:50 | QNX evidence summary, repository link |

- Recording: OBS, 1080p, with a large terminal font.
- Show the QNX screens through an ssh terminal: `pidin`, `ls -l /dev/boom`, `slay`.

### 13.3 Devpost
- Title: "SpotOn: QNX-timed spot spraying for drones" (draft)
- Category: Robotics & Medical
- Bonus: Best use of QNX-specific Technologies (basis: §9)
- Built with: qnx, qemu, px4, mavlink, c, python, pytorch, opencv, rerun
- Description structure: Inspiration / What it does / How we built it / Challenges / Accomplishments / What we learned / What's next

### 13.4 Submission checklist
- [ ] A public repository, an MIT `LICENSE`, a repository newly made during this hackathon
- [ ] The README states the QNX version, the target (QEMU), the toolchain, and how to build and run
- [ ] The README has the QNX evidence (`file: function`)
- [ ] `git ls-files | grep -Ei 'qnx800|\.qcow2|\.img$|\.ifs$|licen[cs]e.*\.(key|txt)$'` finds no suspicious file (our MIT LICENSE is the exception)
- [ ] No QNX performance comparison or figure anywhere in the documents or the video
- [ ] A public YouTube video under 3:00, including a screen running on QNX
- [ ] An English description, a category chosen
- [ ] Build verified from a clean clone
- [ ] Submit by 12/15 22:00 KST (the deadline is 12/16 04:00 KST)

## 14. Draft configuration file (`config/spoton.yaml`)
- Create it from this content in M0, and when a value changes, change this section too.
- A YAML trap: `off`/`on`/`yes`/`no` are read as booleans. That is why the fallback values are `stop`/`blanket`.

```yaml
# SpotOn configuration: single source of truth. SI units unless the key says otherwise.
run:
  field: demo01                # data/fields/<name>
  profile: const5
  seed: 1

network:
  host_ip: 192.168.122.1
  guest_ip: 192.168.122.XX     # fill in after M0 (ifconfig on QNX)
  relay_port: 14550            # host; PX4 SITL GCS link sends here from start-up (source-checked)
  px4_gcs_local_port: 18570    # PX4 side of the GCS link (18570 + instance)
  px4_api_port: 14540          # MAVSDK API link (local 14580 on the PX4 side)
  mavsdk_url: "udpin://0.0.0.0:14540"   # udp:// is deprecated
  guest_mav_port: 14550
  tee_recorder_port: 14600
  tee_perception_port: 14601
  guest_spot_port: 15100
  host_spot_port: 15000
  mav_sysid: 1
  mav_compid: 191              # onboard computer (check MAV_COMPONENT enum)

px4:
  version: v1.18.0             # pin the tag you actually build; record it in the README
  model: sihsim_quadx
  speed_factor: 1              # must stay 1
  rates_hz: {LOCAL_POSITION_NED: 100, ATTITUDE: 50, HIL_STATE_QUATERNION: 50}

mission:
  alt_m: 3.0
  run_in_m: 10.0
  lanes: 3
  setpoint_hz: 50
  profiles:
    const3:   {type: const, v: 3.0}
    const5:   {type: const, v: 5.0}
    const7:   {type: const, v: 7.0}
    step7to3: {type: step, v1: 7.0, v2: 3.0, at_frac: 0.5}
    step3to7: {type: step, v1: 3.0, v2: 7.0, at_frac: 0.5}
    ramp3to7: {type: ramp, v1: 3.0, v2: 7.0}

field:
  n_range_m: [20.0, 100.0]
  e_range_m: [-2.85, 2.85]     # 3 lanes 1.9 m apart under a 2.0 m boom: passes overlap by 0.10 m
  border_m: 8.0
  px_m: 0.005
  crop_row_spacing_m: 0.5
  crop_spacing_in_row_m: 0.25
  crop_radius_m: [0.05, 0.10]
  weed_density_per_100m2: 15
  weed_cluster: {centers_per_100m2: 3, sigma_m: 0.6}
  weed_radius_m: [0.04, 0.15]
  weed_style: easy             # easy (HSV-separable) | hard (needs NN)

camera:
  fps: 30
  size_px: [640, 640]
  footprint_m: [3.2, 3.2]      # along, across
  ahead_m: 3.5
  motion_blur: true
  pose_noise_m: 0.0

detector:
  kind: hsv                    # hsv | nn
  conf_min: 0.5
  hb_hz: 10
  hsv: {lower: [30, 80, 80], upper: [45, 255, 255], min_area_px: 30}   # tune to the field palette
  nn: {weights: models/ssdlite_weeds.pt, input: 320}

boom:
  n_nozzles: 4
  spacing_m: 0.5
  band_m: 0.5
  x_boom_m: 0.0
  banks: [full, distance, time]  # bank 0 drives /dev/boom/0..3
  watchdog_ms: 50

planner:
  tick_ms: 1
  lag_open_s: 0.060            # assumption until sourced
  lag_close_s: 0.040           # assumption until sourced
  drift_tau_s: 0.12            # assumption: k * t_fall
  margin_m: 0.05
  v_nom_mps: 5.0
  v_min_mps: 0.5
  v_max_mps: 8.0
  min_on_s: 0.04
  min_off_s: 0.04
  gap_merge_m: 0.10
  heading_tol_deg: 15
  extrap_max_s: 0.10
  tel_timeout_ms: 100
  hb_timeout_ms: 200
  fallback: stop               # stop | blanket
  max_windows_per_nozzle: 64

sched:                         # QNX priorities: 1-63 need no ability; 64-253 need PROCMGR_AID_PRIORITY
  exec_prio: 60
  tel_prio: 50
  boom_wd_prio: 55
  det_sporadic: {prio: 30, low_prio: 10, budget_ms: 2, period_ms: 20, max_repl: 8}
  out_prio: 20                 # edge and status reports; the target image's network stack runs at 21
  cpuhog_prio: 15              # E4 background load: below everything SpotOn needs, that stack included
  ablation_exec_prio: 12       # E4 ablation: the executor moved below that load

plant:                         # "true" physics, used only by the host evaluator
  lag_open_s: 0.060
  lag_close_s: 0.040
  jitter_s: 0.005
  drift_tau_s: 0.12
  flow_lpm: 0.8                # per nozzle, assumption
  hit_threshold: 0.9
  crop_hit_threshold: 0.1
  grid_m: 0.01
```

## 15. References
- Status of checking: ✅ checked / ⚠️ needs checking
- Open each one yourself before you cite it.

- ✅ marks an item that a verification agent checked in the documentation or the source on 2026-12-03. Check it again on the real thing in M0 nonetheless.

| Source | URL | Status |
|---|---|---|
| PX4 SIH (environment variables, wind, headless) | https://docs.px4.io/main/en/sim_sih/ | ✅ |
| PX4 SITL prebuilt packages | https://docs.px4.io/main/en/simulation/px4_sitl_prebuilt_packages.html | ✅ (but not in Releases) |
| PX4 MAVLink profiles, rate requests | https://docs.px4.io/main/en/mavlink/mavlink_profiles.html | ✅ |
| PX4 MAVLink receiver (handling of the peer address) | https://github.com/PX4/PX4-Autopilot/blob/main/src/modules/mavlink/mavlink_receiver.cpp | ✅ |
| PX4 HIL_STATE_QUATERNION stream | https://github.com/PX4/PX4-Autopilot/blob/main/src/modules/mavlink/streams/HIL_STATE_QUATERNION.hpp | ✅ |
| MAVSDK-Python migration (4.0) | https://mavsdk.mavlink.io/main/en/python/migration.html | ✅ |
| QNX `mkqnximage` | https://www.qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.utilities/topic/m/mkqnximage.html | ✅ |
| QNX `slm` | https://www.qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.utilities/topic/s/slm.html | ✅ |
| QNX abilities (`procmgr_ability`) | https://www.qnx.com/developers/docs/8.0/com.qnx.doc.security.system/topic/manual/abilities_reference.html | ✅ |
| QNX scheduling priorities | https://www.qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.sys_arch/topic/kernel_Scheduling_priority.html | ✅ |
| QNX `procnto` (1 ms tick, `-C`) | https://www.qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.utilities/topic/p/procnto.html | ✅ |
| QSTI QEMU getting-started guide | https://www.qnx.com/developers/docs/qnxeverywhere/com.qnx.doc.target_images/topic/qsti_qemu/getting_started.html | ✅ |
| QNX public image build (sshd settings) | https://gitlab.com/qnx/custom-target-image-builds | ⚠️ source, not documentation |
| MAVLink common messages | https://mavlink.io/en/messages/common.html | ⚠️ |
| MAVLink C library | https://github.com/mavlink/c_library_v2 | ⚠️ check the licence |
| Rerun | https://rerun.io | ⚠️ |
| torchvision detection models | https://pytorch.org/vision/stable/models.html | ⚠️ |
| Hackathon rules | https://qnx.devpost.com/rules | ✅ (checked 2026-12-01) |

## Appendix A. Progress report template
Copy `docs/progress/TEMPLATE.md` and use it as `Mx.md`.

## Change history
- 0.1 (2026-12-03): First draft.
- 0.2 (2026-12-03): Reflects the results of checking the documentation and the source.
  - PX4's `.deb` is not in Releases, so a source build became the default.
  - Reflects the API change of MAVSDK 4.0 and `udpin://`.
  - Corrected the SLM restart element to `SLM:repair` and added the restart limit.
  - Added the `procmgr_ability` pattern and the priority ranges.
  - Added the QSTI run method and the account information.
  - Added the default path of HIL_STATE_QUATERNION (19410, 25 Hz) and the field units.
  - Added the fact that the tick cannot be changed (`ClockPeriod` is read-only).
- 0.3 (2026-12-05): What changed during implementation. Where it differs from the body, this entry takes precedence.
  - **Environment:** the development PC is WSL2 Ubuntu 24.04 on Windows 11 (KVM and libvirt `virbr0` checked).
  - **Clock alignment (§6.4):** the "minimum of the last 2 s" method was biased by about 40 ms. It was replaced by `qnx/common/clocksync.c` (the minimum over four 0.5 s blocks + a slope estimate; reset when it jumps by more than 0.5 s). The evaluator does not use the offset the scheduler reports; it aligns the clocks separately with `clock.csv`.
  - **Three PX4 patches (`third_party/px4/`):** fill `HIL_STATE_QUATERNION.time_usec` with the simulation time; lower the SIH GPS noise to RTK level (an assumption); pace the SIH loop on absolute time so that it matches the wall clock (it was originally about 2.4 % slow).
  - **Origin:** the origin of the field coordinates is obtained from `HOME_POSITION`.
  - **Scheduler structure (§4.2):** the execution logic that has nothing to do with QNX was split out into `core.c`. The host reference scheduler (`host/spoton/refsched.py`) loads the same C code as `libspotplan.so`. It is for development, and its results are not used as product figures.
  - **No correction for the estimate's delay.** The PX4 estimate is about 5 ms later than the ground truth, but the detection positions are computed from the same estimate, so the two cancel.
  - **Metrics (§10.2):** added `center_err_cm` (the distance between the centre of the spray strip and the centre of the weed, computed from ground truth alone). `edge_err` depends on the scheduler's coordinate estimate, so it stays as a reference metric.
  - **STATUS (§5):** added the field `out0` (the output bits of bank 0).
  - **boom (§4.3):** an edge closed by the watchdog carries the silence time (ms) in the place of `planned_s_m`. The watchdog check period is 10 ms. The number of nozzles is read from the configuration.
  - **MAVLink headers:** not put in the repository; `scripts/fetch_mavlink.sh` fetches a pinned commit.
  - **Supervisor (§4.4):** SLM is the default; when an experiment starts it with different options, the supervisor of `qnx/tools/spotsup.c` is used.
  - **Accounts:** boom 801:801 (`spray`), events group 802 (`spraylog`), spraysched 802:801, bridge 803:802.
  - **Design-comparison options:** `spraysched -p <prio>` (E4), `bridge -D fifo:<prio>` (E5).
  - **Unchecked:** there was no QNX SDP yet, so the QNX code of §4.1–§4.5 could not be built with `qcc`. The guest evidence of M0 gates 1–3 and of M1–M4 is empty.
- 0.4 (2026-12-06): What was checked on the real QNX and changed. Where it differs from the body or from 0.3, this entry takes precedence.
  - **QNX install and target (§4.0):** SDP 8.0 and the QSTI QEMU image were installed with `scripts/qnx_sdp_install.sh` (the command-line tool of QNX Software Center). The image is not modified. The guest is started by `scripts/run_qnx_vm.sh`, which launches QEMU directly. It uses the same arguments as the SDP launcher (`mkqnximage --run`), minus the display device and with 4 vCPUs.
  - **Accounts (§4.0):** sshd blocks root login. Connect as `qnxuser` and deploy and control with `sudo -n`. The working directory is `/data/spoton`.
  - **SLM (§4.4):** to avoid touching the `slm` that the image uses, the same executable is copied under the name `slm-spoton` and started as a separate instance (`-n /dev/slm-spoton`).
  - **Priorities (§4.5, §14):** the image's network stack (`io-sock`) runs at priority 21. Telemetry and detections both pass through this stack, so the only load that we can say leaves SpotOn unaffected is one that runs below 21. The load of E4 was changed to 15 (`sched.cpuhog_prio`), the reporting threads (`out_tx`, `status`) to 20, and the executor of the E4 comparison group to 12 (`sched.ablation_exec_prio`).
  - **SLM dependencies (§4.4):** the default kind of `<SLM:depend>` (`session`) restarts all the components after one when that one is restarted. Killing boom restarted spraysched and bridge too, and the plan was lost. It was changed to `state="stateless"`, so that it fixes only the start order and restarts only the one that died. `slm` is started with `-R 30/min`.
  - **Scheduler restart (E8):** the bridge remembers the run the host started (`START_RUN`, `SET_FALLBACK`) and sends it again to the restarted `spraysched`. Windows that were detected before the restart but not yet sprayed are lost.
  - **A defect that E8 found, and its fix (§4.3, §8 item 4):** when only spraysched was restarted, the new scheduler that came back within 50 ms held off the watchdog while knowing nothing about the valves the old one had opened, so the valves stayed open until the next command arrived (52 m of spray outside the plan in a check flight). Two places were fixed. boom now closes everything as soon as the control connection closes (`CTRL_GONE`, value 9). spraysched sends everything OFF (`RESTART`) first every time it connects to the driver. The watchdog covers the "alive but silent" case.
  - **Fault injection (§10.1):** E6 and E8 kill at the moment two nozzles are open, not at a fixed point (`boomctl waitopen`, `fault.sh slay-open`). Killing when the valves are closed would never show the stuck-open case. A `hang` variant was added to E8 (`fault.sh hang-open`: SIGSTOP for 300 ms) to check the watchdog separately.
  - **E5 pre-check:** even with the three processes pinned to one CPU, or the guest started with one vCPU, and 160,000 datagrams per second (32 detections each), telemetry stayed at 100 Hz whether `det_rx` was sporadic or FIFO 55. We think this is because the receive path is short and the executor caps the detections it takes per tick at 64. E5 flies both variants under the original condition (20,000 per second), and if there is no difference, we report that there is none.
  - **Self-diagnostic metrics (§10.2):** the counters in STATUS are cumulative since the scheduler started. The evaluator uses the increase within the recording interval, not the maximum. It counts, per event, how many times the driver closed the valves by itself (`watchdog_trips`, `ctrl_gone_closes`).
  - **Test-bench clock (§6.4; the remedy was changed in 0.5):** PX4 uses the host's `CLOCK_MONOTONIC`, and the guest sets the frequency of its own clock from the virtual timer at boot. On WSL2, `systemd-timesyncd` and WSL's own Windows clock synchronisation adjusted the kernel clock in opposite directions, and the speed wandered by up to about 2 %. This does not happen between two real clocks, so we treated it as a defect of the test bench, and before a flight `spoton.clockcheck` checks the host clock (500 ppm) and the guest clock (1000 ppm). If the check fails, we do not fly.
  - **Figure:** `spoton.spraymap` draws the spray strips of one run, per mode, over the field image.
- 0.5 (2026-12-06): The test-bench clock and the M2 gate. Where it differs from 0.4, this entry takes precedence.
  - **Test-bench clock (§6.4):** we did not touch the host's time-service settings; instead we removed the adjusted clocks from the measurement path.
    - The lockstep loop of PX4 SIH paces itself with `CLOCK_MONOTONIC_RAW` instead of `gettimeofday()` (`third_party/px4/sih_realtime_pacing.patch`).
    - The guest is started with `-cpu host,+invtsc`. QEMU tells the guest the TSC frequency, so the guest does not measure it with the virtual timer at boot. If it measured and used that, the guest clock would be off by a fixed amount equal to how far the host clock was off at that moment.
    - The times of the recorder and of the host reference scheduler are `CLOCK_MONOTONIC_RAW`.
    - **Pre-flight check** (`spoton.clockcheck`): compares the speed of the guest clock with the host raw clock. The limit is 200 ppm (the tolerance of two crystal oscillators taken as 100 ppm each). For the adjusted host clock it only reports how much it is adjusted.
    - **Post-flight check** (`evaluator.clock_quality`, `timing.clocks`): from the recording it measures the speed of the PX4 simulation clock (limit 200 ppm) and the deviation from a straight line (limit 2 ms). If the simulator stops and then goes on, it shows up here. For the scheduler clock it only reports the same values (in the fault experiments datagrams are delayed on purpose, so it cannot be used for a verdict).
    - A run that fails either check has its name in the summary (`summary.md`).
    - First flight (one `const5`): it passed the pre-flight check; the PX4 clock was +0.2 ppm with a deviation of 0.38 ms. The error of the scheduler's clock alignment (`clocksync.c`) was 0.39 ms at p95 (37–62 ms before the fix).
  - **Edge agreement of the M2 gate (§11):** measured on a real flight recording instead of a synthetic scenario. For every planned edge of the `full` mode, the evaluator's `command_agreement()` applies the same model as the planner (valve lag, fall) at the estimated position at the time the driver stamped the edge, computes the landing coordinate and compares it with the planned coordinate (`timing.full_cmd_vs_plan_cm`). Edges deliberately moved by valve protection (`min_on`, `min_off`) are counted separately.
- 0.6 (2026-12-06): The clock alignment was changed to `TIMESYNC` and metrics were added. Where it differs from 0.5, this entry takes precedence.
  - **What we found:** when the experiments were first run, the post-flight check filtered out two flights (the PX4 clock was 4.2–4.4 ms off a straight line). In one of those flights the scheduler's clock alignment was biased by 4 ms for most of the flight (`sched_clock_est_err_ms` median −4.1 ms, `full_cmd_vs_plan_cm` median 2 cm). That experiment was discarded.
    - The cause is in the PX4 lockstep SITL. The MAVLink sending thread and the publishing thread race at every 4 ms simulation step, so a message sometimes leaves carrying a sample one step old. Such a message arrives on time with a stamp that is 4 ms early.
    - The share of such messages in the ground-truth stream differed every time PX4 was started: 5 %, 8 %, 11 %, 25 %, 29 %, 29 %, 31 %, 49 %, 91 %.
    - If the clock is aligned with the sample's stamp, the floor rises by 4 ms while only such messages arrive. The estimator of 0.3 (four 0.5 s blocks) followed that floor after 2 s. The evaluator's clock map and the post-flight check used the same stamp.
  - **The fix (§4.1, §6.4):** align the clock with `TIMESYNC`, whose stamp is taken at the moment of sending.
    - bridge and recorder request 20 Hz with `MAV_CMD_SET_MESSAGE_INTERVAL` (`px4.rates_hz.TIMESYNC`). Only what PX4 sent on its own (`tc1 == 0`, sending component 1) is used.
    - The estimator (`qnx/common/clocksync.c`) accepts observations of two kinds. Only `SENT` (`TIMESYNC`) builds the clock model (floor and slope). `SAMPLE` (the stamp of a position sample) becomes an observation only when `SENT` has been missing for more than 2 s, and it does not teach the slope. This is because, if the slope is fitted to observations mixed with old samples, one new sample after an old stretch looks like drift (checked by a unit test).
    - The memory grew from 0.5 s × 4 to 1 s × 64. The floor does not move even if the link slows for a while.
    - The recorder adds a `sent` column to `clock.csv` and writes the `TIMESYNC` pairs and the ground-truth stream pairs together. The evaluator's clock map uses the floor of both.
    - A condition was added to the post-flight check. At least 2 `TIMESYNC` per second must arrive in the judged interval (`clockcheck.px4_min_time_sync_hz`).
    - Four confirmation flights (`const3`, `const5`, `const7`, `step7to3`, with 8–49 % old messages): all four passed the check. The error of the scheduler's clock alignment was 0.14–0.19 ms at p95, and the commands of `full` lay within 0.17–0.43 cm at p95 and at most 0.79 cm of the planned coordinates.
  - **Metrics (§10.2):** added `edge_err_on_est_cm` and `edge_err_off_est_cm`. They apply the landing model not to the ground-truth trajectory but to the recorded estimated trajectory, that is, the frame in which the plan was made.
    - `edge_err` (ground-truth trajectory) contains the error of the PX4 estimate. In seven flights the estimate was behind the ground truth along the track by a median of 1.5–3.5 cm (3.5–8.6 ms in time) and also moved within a flight (width of the 5–95 % range 6–12 cm). The part common to detection and spraying cancels (0.3). The amount that changes within 1 s was 3 cm at p95.
    - The values on the estimated trajectory contain only the scheduler's and the valve's share. In the confirmation flights, p95 was 3.1 cm at 3 m/s, 5.5 cm at 5 m/s and 7.5 cm at 7 m/s. The assumed valve jitter (σ 5 ms) alone gives 1.96·σ·v = 2.9, 4.9, 6.9 cm.
    - Therefore the "E1 `|edge_err|` p95 at most 5 cm" of §10.3 reaches the limit at 5 m/s and exceeds it at 7 m/s from jitter alone, with the assumed plant. On the ground-truth trajectory it is exceeded even at 3 m/s. We did not change the target; we report it as missed.
    - `spoton.report` writes two more tables into `summary.md`. One splits the error of E1 `full` into four stages (command against plan, landing on the estimated trajectory, landing on the ground-truth trajectory, strip centre against weed), and the other lists, for each target of §10.3, the measured value and whether it was met.
    - Added a "no valve jitter" case to E9.
  - **Recording rule:** the figures we publish come only from runs flown on one commit with a clean working tree.
    - If the tree is not clean, the recorder appends `-dirty` to the commit hash in `run.yaml`. `experiments/summary/`, which the experiment writes itself, is excluded from this judgement.
    - We put the `meta.yaml` and `truth.json` of the fields that the experiments create (`data/fields/field_s02`, `field_s03`) into the repository. The first experiment run created these files anew, and all the flights that followed were recorded as `-dirty`.
  - **Camera (§4.9):** motion blur is implemented (a box filter along the direction of travel, speed × exposure of 2 ms). We corrected the README's "no blur".
- 0.7 (2026-12-06): Four defects that the first experiment found were fixed. Where it differs from 0.3–0.6, this entry takes precedence.
  - **First experiment (commit `7a580bb`, 18 runs of E1–E3):** all passed the clock check. The hit rate of `full` was 0.97–1.00 at 3 m/s, 0.98–0.99 at 5 m/s, 0.92–0.96 at 7 m/s, 0.86–1.00 on steps and 0.94–0.98 on ramps. Examining the missed weeds one by one, we found the four below. The first is a defect of the test bench, so these 18 runs are not used as results. Everything is flown again on the fixed commit.
  - **Test bench: there were two coordinate frames of the ground truth (§6.5).**
    - Two processes convert the ground truth (latitude and longitude) into local coordinates. Perception draws the camera frame it saw in place, and the recorder writes `truth.csv`. Both computed the origin backwards from the first `HOME_POSITION` they received (0.3).
    - PX4's first home (stamp 0.04 s) is the raw GPS value from before the estimator fixed its origin (0.63 s), and the homes it sends later have a different value. The two processes received different homes, so the camera's frame and the evaluator's frame were offset by a constant that differed from flight to flight. In the 15 runs checked it was −4.4…+2.5 cm to the north and 0…+4.3 cm to the east.
    - The evaluator therefore looked for weeds at places off by that much from where the camera had shown them. The worst flight (`step3to7`, 62 of 72) was −4.4 cm to the north.
    - The recorder asked for `GPS_GLOBAL_ORIGIN` with `SET_MESSAGE_INTERVAL`. PX4 does not send this message periodically (0 in the recording). It sends it only when the origin changes and when it receives `MAV_CMD_REQUEST_MESSAGE`.
    - The fix: `mavio.TeeLink` asks with `MAV_CMD_REQUEST_MESSAGE` every second until it receives the origin, and uses only `GPS_GLOBAL_ORIGIN` as the origin. PX4 gives the same value every time it is asked. It refuses a request that arrives before the estimator has fixed its origin and sends it once when the origin is fixed. If a different origin arrives during a flight, we only count it (`origin_changes` in `recorder.json`).
    - Added the post-flight check `truth_frame` (§6.5, setting `framecheck`). A failed flight is discarded and flown again exactly like a flight that failed the clock check (§10.1). `summary.md` states the largest offset between the two frames in one sentence.
  - **Planner: finished windows swallowed weeds in the lane after the next (§7.1 item 5, §7.2).**
    - A finished (DONE) window is kept so that the valve is not opened again when the same weed is reported again. It was not deleted until the table was full, and a report in the same direction within `gap_merge_m` was regarded as "already sprayed".
    - The first and third lanes run in the same direction and pass the same stretch with the same along-track (north) coordinate. If a weed in the third lane overlapped the stretch the same nozzle had sprayed in the first lane, it got no window. In `E1-const3-s3` of the first experiment, weed 58 in the third lane was detected twice and never sprayed (it overlapped the window 26.90–27.20 m of weed 23 in the first lane).
    - The fix: a finished window is deleted on the tick where the direction of travel differs by more than `heading_tol_deg`. "Already sprayed" applies only when the finished window covers the weed's own `[c·u − r, c·u + r]`.
  - **Planner: there was no margin sideways (§7.1 item 3).** A window was made only for nozzles whose strip touched the weed disc. A weed ending within `margin_m` of the neighbouring strip got no nozzle for that strip, so if the estimate was off sideways by a few cm, the edge stayed dry. `r + margin_m` is now also used when choosing nozzles. The evaluator's target mask (`target_mask`) was changed to the same rule.
  - **Field: the passes did not overlap (§10.1, §14).**
    - The lane spacing was 2.0 m, equal to the boom width, so the strips of neighbouring passes just touched. The estimate moves sideways between two passes. In `E1-const3-s1` of the first experiment, the two strips over weed 26 were 4 cm apart (edges −1.01 m and −0.97 m).
    - The field width was reduced to 5.7 m (`field.e_range_m: [-2.85, 2.85]`). The lanes are 1.9 m apart and neighbouring passes overlap by 10 cm. The outer nozzles go 5 cm beyond the field edge. A weed in the overlap is sprayed twice.
    - The crop rows are centred on the field (12 rows as before). The three fields used in the experiments were made again at the new width: 69, 62 and 55 weeds.
  - **Confirmation flights (commit `8d8254a`, seed 1, three E1 and two E2):**
    - All five passed both checks. The difference between the two frames was within 0.15 cm to the north and 0.68 cm to the east (limit 1.5 cm).
    - Hits of `full`: `const3` 69/69, `const5` 69/69, `const7` 67/69, `step7to3` 68/69, `step3to7` 69/69. The first experiment with the same seed gave 71/72, 71/72, 69/72, 71/72, 62/72 (the field is different, so the number of weeds is different).
    - In the same flights `time` scored 0.93, 0.96, 0.86, 0.61, 0.83 and `distance` 0.13, 0.41, 0.09, 0.07, 0.10.
    - All three misses (two weeds) lie in the 7 m/s stretches, and the assumed valve jitter was the main share: one case where the closing edge was 11.9 ms (2.4σ) early, and one where the opening edge was 8.6 ms (1.7σ) late. At 7 m/s one σ of jitter is 3.5 cm and the window margin is 5 cm. The evaluator draws the jitter from the seed, the nozzle and the index of that nozzle's spray, so in flights over the same field the same weed mostly gets the same jitter.
    - We did not add a margin that grows with speed (opening earlier and closing later by the valve's time error). It would increase the amount sprayed and would amount to tuning the planner to the jitter value we put into the evaluator. We report the result as it is.
  - **The error of the estimate was measured again in a single frame (it replaces the figures of 0.6).** In the five confirmation flights the PX4 estimate was behind the ground truth along the track by a median of 0.9–5.1 cm (3.1–8.3 ms in time), and the width of the 5–95 % range within one flight was 6.9–8.7 cm. The amount that changes within 1 s was 2.9–3.2 cm at p95. Sideways the lane mean was −1.1…+1.5 cm, the 5–95 % width 5.3–6.6 cm and the change within 1 s 2.3–2.8 cm at p95.
  - **Figure:** `spoton.sprayanim` draws a GIF of the vehicle passing one stretch and the spray strips of the three modes. The strips are exactly the stretch from which the evaluator computes the metrics (valve lag, jitter and fall model applied).
- 0.8 (2026-12-06): The results of the full re-flight, and what we decided while reading the results. Where it differs from 0.3–0.7, this entry takes precedence.
  - **Full re-flight (commit `49fb382`, clean working tree):** 18 core runs (E1–E3) and 36 fault runs (E4–E8, E10) were flown, and E9 was evaluated again.
    - All 54 runs passed both test-bench checks (clock, ground-truth frame). There are 0 recordings discarded and flown again after failing a check.
    - `full` hit 1,104 (98.9 %) of the 1,116 weeds in core. `time` hit 878 (78.7 %) and `distance` 276 (24.7 %).
    - Of the seven targets in §10.3, six were met. The one missed is the edge error of E1 (p95 7.06, 8.21, 9.79 cm against a target of 5 cm). It is as analysed in 0.6, and we did not change the target.
    - A difference from the hypothesis of §7.3: at 5 m/s the three modes were not similar. `distance` scored 53.0 % (`full` 100.0 %, `time` 93.6 %). Its edges were late by a median of about 10 cm, and the window margin is 5 cm. About 7 cm of that 10 cm is because the last sample position is not advanced to the present (the age of the sample), and 3–4 cm because the vehicle flew at 5.2 m/s instead of the commanded 5.0 m/s. The hypotheses for 3 and 7 m/s and for the speed-change stretches matched the measurements.
    - The tables and figures are in `experiments/summary/`, and the interpretation is in `docs/progress/M5.md`.
  - **A flight that ended without a result (§10.1):** in the first flight of `E1-const5-s2` in core, PX4 SIH did not advance the simulation time further while hovering after take-off. Telemetry had stopped, the scheduler was closing the valves with `TEL_STALE`, and since it was before the spray stretch there is no result file. The suite reported this flight as failed and flew the same condition again (62/62). The recording is kept outside the repository (`experiments/runs_dev/failed/`). We could not identify the cause inside PX4.
  - **How to read the strip-centre error (§10.2):**
    - A nozzle also opens for a weed that ends within `margin_m` beside its strip (0.7). When a strip made this way joins a neighbouring window of the same nozzle through valve protection (§7.2: if a nozzle would have to open again before the minimum off time, merge the windows), the strip becomes much longer than the weed beneath it, and the centre of the strip moves away from the centre of the weed.
    - Because of these strips, the p95 of `center_err` becomes large even with no timing error. `E3-ramp3to7-s3` hit all 55, yet p95 of `full` was 13.79 cm (4 such strips among 60). The windows of the three modes are the same, so the comparison between modes is not affected.
    - We did not change the evaluator. The legend of `summary.md` says so, and the README's mode table does not include this column.
  - **How to read `unplanned_spray_m` (§10.2):** even in flights without a fault, 0.5–2.1 m appears at 5 m/s. It comes from the ground between two windows merged by valve protection, from the strip of a neighbouring nozzle opened for a weed ending within the margin at the side, and from edge error. Read the values of the fault experiments on top of this baseline.
  - **Acceleration stretches (§7.2):** `full` assumes the speed stays the same while the valve opens and the spray falls (0.18 s with the assumed values). When analysing the first experiment we went on after calculating this error as about 2 cm (`docs/progress/M5.md`). In the re-flight, looking at the two weeds sprayed during the 3→7 m/s acceleration (26 and 45 in `E2-step3to7-s2`), the errors were 3.1 cm and 4.1 cm. We did not add an acceleration term, and we wrote it in the README's limitations.
  - **Missed weeds (§10.3):** of the 12 weeds `full` missed in core, 11 were mainly due to the assumed valve jitter (jitter 7.4–12.4 ms on that edge, 5.6–9.6 cm on the ground, window margin 5 cm), and 10 were weeds sprayed at more than 7 m/s. The decision of 0.7 not to increase the margin with speed stands.
  - **Speed (§10.1):** the speed of a profile is the commanded value. Inside the field the median real speed was 3.08 for `const3`, 5.16–5.22 for `const5` and 7.33–7.35 m/s for `const7`. The metrics are computed from the real trajectory, so nothing changes, and we wrote this fact in the README.
  - **What we confirmed in the fault experiments (§8, §10.1):**
    - E4: the design (executor priority 60) hit all 186 under load, and the comparison group (12) hit 5. In two of the comparison group's three runs the watchdog closed the valves after silences of 55.0 ms and 58.0 ms.
    - E5: the design and the comparison group both hit 186 and dropped no detections. **The effect of the sporadic budget was not measured.** What §8 item 6 (detection flood) says, "the telemetry path is not affected", holds for both settings under this condition. We wrote it that way in the README's thread table.
    - E6: in all five runs the restarted driver closed the remaining valves and the scheduler opened them again as planned. No valve stayed open past its window. Every time we missed the one weed that was under the boom at that moment (while closing and opening again, the spray from the assumed valve was about 20 ms late).
    - E7 `stop`: it hit 45 of 69. The rest were at places the boom reaches only after the detector had died.
    - E7 `blanket`: it hit all 69 and used 1.92 L (0.083 L without a fault). **The scheduler does not know where the field ends, so it also sprayed in the run-in and run-out.** We add this limitation to item 2 of §8: `blanket` opens by speed alone.
    - E8 `kill`: the driver closed at once on seeing the connection end (0 ms of spray outside the window). We missed four weeds that were in the plan of the dead scheduler (the limitation written in 0.4).
    - E8 `hang`: the watchdog closed after a silence of 50.1–59.0 ms (limit 60 ms). We missed three weeds.
    - E10: `TEL_STALE` came on for 200–300 ms and then cleared. There was neither an open valve nor a window in that interval, so neither the closing action nor a miss was observed. This experiment shows only that the failsafe triggers.
    - Invariant violations: 0 in 54 runs.
  - **Perception metric (§10.2):** `det_recall` is the share of weeds that were reported at least once. It was 1.00 in 48 runs, and 0.68–0.72 in the six runs of E7 where we killed the detector.
    - The camera's field of view (3.2 m) is wider than the boom (2.0 m), so weeds in the neighbouring lane are also reported. That is why in E7 "weeds that were ever reported" outnumber "weeds that could have been sprayed".
    - The perception process writes `det.csv` out every 15 frames. In a flight that was killed, the detections of the last 0.5 s may be missing from the file (the scheduler received them).
  - **The self-diagnostic value `overruns` (§10.2, §10.4):** the test bench's guest is a virtual machine whose virtual CPUs the host can pause, so this value includes those pauses. The legend of `summary.md` says "not a measurement of the operating system". The README's body does not use this value.
  - **Time one run takes (§10.1):** 2–3 minutes with preparation and evaluation (about 44 minutes for the 18 core runs, about 83 minutes for the 36 fault runs).
  - **Documents:** the README's Results were moved from the `summary.md` of this re-flight. The figures of the video script (`docs/video/script.md`) and of `docs/devpost.md` come from the same source.
- 0.9 (2026-12-06): What a check that cloned afresh and followed the README found. Where it differs from 0.3–0.8, this entry takes precedence.
  - **Two defects in the README path (commit `3038135`):**
    - When `scripts/px4_build.sh` was run in a shell with the repository's venv active, CMake picked the Python of that venv. It has no PX4 build packages, so configuration failed and PX4's Makefile deleted the build directory. The script now changes `VIRTUAL_ENV` to PX4's own venv and clears `CONDA_PREFIX`, `PYTHONPATH` and `PYTHONHOME`.
    - `qnxsdp-env.sh` clears `PYTHONPATH`. We changed the README's QNX build line to a subshell.
  - **Test bench: the simulation clock fell behind all at once (§6.4).**
    - PX4's simulation loop is sometimes held up by tens of ms within 10 s of start-up. The pacing patch of 0.5, when it fell more than 50 ms behind, did not catch up but started the timeline anew on the spot. The simulation clock then keeps running behind real time by the amount it fell behind.
    - On the first start with a new build directory (no parameter file), going over 50 ms was frequent. When we flew one lane (30 weeds) with the host reference scheduler, in the three runs with the parameter file removed there was a step of 47–53 ms and `full` hit 4, 2 and 2. The flight with the file in place hit all 30 with no step.
    - The bridge aligns the clock with the floor of one-way stamps (§6.4), so it sees this step as a slowed link.
    - In the check's demo flight (first start of PX4, QNX guest) the clock fell 57 ms behind at the 5 s point of the recording, and the scheduler's offset was wrong by 57 ms for 66 s. The first lane and two thirds of the second lane sprayed in that time landed about 28 cm early. `full` hit 29 of 69.
    - The post-flight check (0.5) passed this flight, because it looked only from 10 s before the first edge.
  - **The fix (commit `41428c9`):**
    - Pacing patch: after a step that finished late, it keeps stepping without resting until it catches up with the deadline. The timeline starts anew only at start-up and when it falls more than 1 s behind.
    - The interval of the post-flight check: from 66 s before the first edge (65 s that the bridge remembers, plus one block) to the last edge. If the first `TIMESYNC` of the recording is later than that, from there. This is because the bridge's estimator also starts anew when `TIMESYNC` first arrives after not having come.
    - Only complete blocks are judged, and the block after the one that contains the last edge is also looked at (a step that arose within a block shows up in the next block). The fragment of a block at the end of the interval may contain only a stamp one step old (0.6). After widening the interval and re-measuring the 54 recordings, that fragment came out 4 ms high in three recordings.
    - Confirmation: in three flights with the parameter file removed, the loop was held up by 58, 28 and 52 ms and then caught up. There was no step, and `full` hit all 30 in all three. The scheduler's offset error was 0.02–0.10 ms at the median.
  - **The 54 recordings (0.8):** we did not fly again. We evaluated again with the fixed evaluator.
    - All 54 passed the widened check. The speed of the PX4 clock was −0.6…+0.5 ppm and the deviation from a straight line was 0.38 ms at most (the values measured over a 10 s interval in 0.8 were −2…+1 ppm and 0.51 ms).
    - No value outside `timing.clocks` changed in the 54 runs. What changed in `summary.md` is one line with the clock sentence.
    - The changed pacing branch (when it falls more than 50 ms behind) did not run in the judged intervals of the 54 runs. Had it run, a step of 46 ms or more would remain.
  - **A remaining limit:** the recorder starts a little later than the relay. A step that arises after the bridge has received its first `TIMESYNC` and before the recorder has started is not in the recording, so the check cannot see it. Such a case shows up in `timing.sched_clock_est_err_ms` (the difference between the scheduler's estimate and the recorder's clock map).
- 0.10 (2026-12-06): What was decided in M6 (preparing the video and submission).
  - **Video documents (§13.2):** split into `docs/video/script.md` (the scene table, the narration, and the sources of the figures) and `docs/video/shots.md` (per scene: the screen layout, the commands, what must be readable on the screen, the seconds).
  - **Scripts for filming:**
    - `scripts/demo_scene_run.sh`: brings up the speed-step flight (`step7to3`) in the Rerun viewer.
    - `scripts/demo_scene_faults.sh`: puts three faults into one 5 m/s flight, one per lane, and at the end shows the log that was printed on the guest during that flight.
    - `scripts/demo_scene_guest.sh`: brings up the guest's thread list and the edge stream of `/dev/boom/events` in a neighbouring terminal.
    - The recordings of these flights accumulate in `experiments/runs_video/` (excluded from git). They are not results.
  - **The content of the fault scene differs from the table in §13.2.**
    - It has four clips: killing the scheduler, killing the valve driver, stopping the detector, and the permission table (`scripts/qnx_perms_demo.sh`).
    - The two kills use `fault.sh slay-open`, which kills at the moment two nozzles are open, instead of `slay`. The process has to die while the chemical is flowing, so that the screen shows the driver closing the valves.
    - We did not include a `cpuhog` clip. A screen in which nothing changes has nothing to show. The narration of the results scene tells the result of E4.
  - **Attach a pty to the ssh connection of the edge stream (`ssh -tt`).** Without a pty, even if Ctrl-C drops the connection, the guest's `boomctl events` stays until the next edge arrives.
  - **Testing the scene scripts:** we ran the fault scene twice and the speed-step scene once without a viewer (`--rerun save`). The times and the terminal output of `shots.md` were copied from those flights. Viewer connection (`--rerun connect`) was checked with a one-lane flight, with a receiver (`rerun --save`) in the viewer's place. The user does the filming with the viewer window up.
- 0.11 (2026-12-06): What was found while verifying a saved Rerun recording. Where it differs from 0.8, this entry takes precedence.
  - **Termination of the perception process (§4.10):** `perception.py` had no SIGTERM handler, so it died on the spot on the SIGTERM that the runner sends when a flight ends. As a result, `camera.rrd` ended without a footer. `rerun rrd verify` failed with `Missing RRD footer` (the viewer opens such a file anyway). Now, on SIGTERM or SIGINT, it ends the loop, closes `det.csv` and exits normally. This is the same method as `recorder.py`. In two test flights after the fix, both `recorder.rrd` and `camera.rrd` passed verification. `tests/test_perception_stop.py` guards this termination.
  - **Detector fault injection (§10.1):** `fault.sh perception-kill` sends SIGKILL. Before it was SIGTERM, but since there was no handler it died on the spot, so the content of the fault is the same as when E7 was flown. The dead detector's `camera.rrd` has no footer.
  - **The `det.csv` of E7 was truncated at the end. The `det_recall` of E7 written in 0.8 is a lower bound.**
    - Cause: the perception process wrote the rows of `det.csv` out to the file every 15 frames (0.5 s). The rows left in the buffer at the moment of death were lost.
    - How we checked: in the 54 result flights we compared the number of detections the scheduler received (the increase of `det_rx` in STATUS) with the number of rows of `det.csv`.
      - Of the 42 runs, leaving out E5 (6 runs where detections were deliberately poured in) and E7, 41 were equal.
      - The remaining one (E8 `kill`) differed by 1. When the scheduler restarts, the counter starts again from 0, so detections between dying and coming back cannot be counted by this comparison.
      - In E7, in five of six runs `det.csv` was 1–4 rows short (all 17 rows).
    - Effect: the "0.68–0.72 in the six runs of E7" of 0.8 is a value counted from the rows that remained in `det.csv`.
      - In two of the three `stop` runs, the rows of 1 weed (no. 21) and 3 weeds (nos. 8, 21, 47) that were sprayed as planned and hit are missing from `det.csv`. Adding these weeds makes it 50 of 69 (0.72) in all three runs.
      - The three `blanket` runs are 4 rows short each. We cannot tell which weeds' rows these are (everything is sprayed, so they cannot be told apart by hits).
      - The hit rate, the amount sprayed and the edge error are computed from the edge records and the ground truth, so they do not change.
    - The fix: the row is written out to the file before the detections of a frame are sent. The detections that the guest received are in `det.csv`. In three test flights in which we killed the detector after the fix, the number of rows and the increase of `det_rx` were equal (46, 30, 53).
    - We did not fly the 54 result flights again. The `det.csv` of the five E7 runs stays truncated.
  - **If you fly with `--rerun connect` without a viewer**, at the end the recorder and perception wait for the connection for 5 seconds each, one after the other. Measured, it was 10 seconds longer than a `--rerun save` flight (82 s, 72 s). Before, perception died without waiting.
- 0.12 (2026-12-06): What we decided after testing the filming set-up with the viewer window up. Where it differs from 0.10, this entry takes precedence.
  - **The viewer window (what 0.10 left to the user):** on this PC's WSL (WSLg) the `rerun` window comes up, and the flight of `scripts/demo_scene_run.sh` shows in it in real time. Two flights with the viewer up passed both test-bench checks (`full` 68/69, 68/69; not results). We checked the screen from the picture of its own window that the viewer saved itself.
  - **The viewer draws on the CPU.** Inside WSL there is no GPU adapter the viewer can use, and a software rasteriser (llvmpipe) is picked up. With another backend that we tried by changing only an environment variable (`WGPU_BACKEND=gl`), the viewer did not come up. We did not install packages.
  - **If you just start the viewer, the guest's virtual CPUs are pushed back.** This is what we saw with the scheduler's self-diagnostic counters (§10.2; not a measurement of the operating system). In flights of the same profile (`step7to3`), the ticks that started late (`overruns`) were 14 without the viewer, 7103 with the viewer just started, and 385 with the viewer pinned to four cores (`taskset -c 0-3 rerun`). In the flight with the viewer just started, the number of ticks run was also 10 % smaller (118 thousand; the other two had 131 thousand and 132 thousand).
  - **What we decided:** `docs/video/shots.md` has the viewer started with `taskset -c 0-3 rerun &`. It also states that the counters of the status panel count from when the guest process started.
  - **Repeat flights of E3 (README):** the fresh-clone check flew the three E3 flights three more times (commits `3038135`, `53eee1c`, `8d25f8c`). All three times `full` hit 185 of 186 (the result flight had 186). The missed weeds in the last two are 44 and 36. The recording of the first one is not kept. We fitted the README paragraph to this fact.
    - Weed 44 got the same jitter in the result flight (opening edge +11.8 ms), and 95.4 % was covered. In the check's flight it was 88.1 %.
    - Weed 36 got a different jitter in the result flight (closing edge −2.9 ms; −12.4 ms in the check's flight). The evaluator draws jitter per nozzle in spray order (0.7), and the number of times that nozzle had sprayed before this weed was 19 in the result flight and 18 in the check's flight. This is an exception to the "the same weed mostly gets the same jitter" written in 0.7.
- 0.13 (2026-12-06): What we found and decided while making the video. Where it differs from 0.10 and 0.12, this entry takes precedence.
  - **In the field picture of the live view, a spray strip is about 2 pixels wide (§4.11).** The field picture is fitted so that the whole field fits on one screen. In a viewer window 1,600 pixels wide, 1 m was about 14 pixels, and the strip of one mode is 0.14 m wide. On that screen we cannot read whether the green strip is over a weed. The field picture does not follow the vehicle.
  - **What we decided:** in `docs/video/shots.md` we wrote that, after the flight has started, you should zoom the field picture by hand. Making the field picture follow the vehicle would be a change in `host/spoton/viz.py` and `recorder.py`, and we did not do it, as a code change before submission.
  - **A replay video (different from "Recording: OBS" in §13.2):** the agent does not record the user's desktop. Instead, we recorded two flights with the scene scripts (`--rerun save`), played them back in a headless viewer, and pasted onto the replayed screen the guest terminal output of the same flight, matched in time, making a 2:50 video.
    - The video and the tools we made are outside the repository. It is not a live screen recording, and we wrote that inside the video.
    - The screens where the field picture follows the vehicle were made by that tool by adding one coordinate frame to the recording. The repository's code is unchanged.
    - The user decides whether to use this video or to film anew as `shots.md` says. Details are in "The replay video" in `docs/progress/M6.md`.
- 0.14 (2026-12-08): Added the conveyor-sorter scene (option A of the proposal the user gave, `docs/SORTER.md`). "One core, two scenes".
  - **The QNX code is unchanged.** The scene is chosen by the guest's `spoton.conf` (`scripts/qnx_scene.sh drone|sorter`). The runner does not fly if the guest's configuration differs from the configuration of the chosen scene (`runner.check_guest_conf`, `qnx_ctl.sh conf`).
  - **Configuration:** `config/sorter.yaml` starts with `extends: spoton.yaml`. A top-level section whose name is given replaces the drone's wholesale; a section not given (`network`, `px4`, `sched` and so on) uses the drone's. The new keys are `scene.name`, `scene.truth`, `scene.labels`, `run.field_prefix`.
  - **The belt simulator (`host/spoton/beltsim.py`) stands in PX4's place.** It sends the same MAVLink messages on the same ports: the encoder value (`LOCAL_POSITION_NED`), yaw 0, and a `TIMESYNC` stamped at the moment of leaving. The ground truth is sent as `ODOMETRY` (MOCAP). The 1e-7 degree (about 1 cm) of `HIL_STATE_QUATERNION` is too coarse for objects 5–9 cm in diameter.
  - **What we found and fixed:** when the simulator loop ran later than the encoder window (10 ms), the encoder reported speed 0. The planner took this as the belt stopping and closed the open windows (full 27/40 in a development flight). We fixed it to keep the last reading from before the start of the window (`tests/test_sorter.py`).
  - **Values we set differently from the proposal (all assumptions):** `belt.run_in_m` 3.0. If the camera sees the first object before 3 m/s is reached, S1 is not a constant-speed test. `drift_tau_s` 0.001. The proposal's 0.015 is too long for the time an air pulse flies a few cm. The public figures to compare with are in `docs/SORTER.md`.
  - **Evaluation:** `target_mask` reads its tolerance distance from `plant.off_target_tol_m` (the drone's 0.10 m if absent). We added `open_s` (the sum of the time valves were open) and `crops` (the number of crops or good items) to the bank metrics. The report summarises a sorter flight in the sorter's words (defects ejected, good items hit). A defect that the host detector did not report counts as missed in all modes, and such a run is written in the summary (in one development flight the host stopped for 1.1 s and 6 of 35 were missed). We exclude `experiments/summary_sorter/` from the recorder's working-tree check (for the same reason as `experiments/summary/`).
  - **Experiments S1–S4 and their targets were written in `docs/SORTER.md` before running on QNX.**
  - **The drone's valve lag (60/40 ms):** it is longer than the public nozzle valve (TeeJet DynaJet HF 6–12 ms, solenoid actuation 21.5 ms). All the results we published lie on top of this value, so we left the value as it is, and in the README we state with sources that it is a conservative assumption (option A, reported to the user). Option B, changing the value and running again, will be done separately if time is left.
- 0.15 (2026-12-09): The rest of the proposal (the README restructure, the codelab, the sorter's QNX experiments). Where it differs from 0.14, this entry takes precedence.
  - **We split the README (this changes §13.1).** The top 8 KB holds the introduction, one figure, the table of the two scenes, *Why QNX*, the QNX evidence table, one results summary table, and the run commands. The evidence table has the columns "file: function to open" and "time in the video". The detailed results and interpretation moved to `docs/RESULTS.md`, the clock story to `docs/CLOCKS.md`, and the original evidence table to `docs/QNX_EVIDENCE.md`. Nothing was deleted.
    - Title: "SpotOn: distance-domain actuation on QNX — spot spraying drone and conveyor sorter". Devpost allows 60 characters for the title, so only the front part (40 characters) is used.
    - The sentence "built during the hackathon": every commit is from 2026-12-05 or later.
    - *Why QNX* contains only guarantees that come from QNX's structure (the driver's close handler, priorities, SLM's partial restart, least privilege). It contains no performance figures and no comparison with another operating system (§13.4).
    - The times in the video refer to the 2:50 replay video outside the repository (0.13). If the video is made again, they must be corrected.
  - **Devpost (this changes §13.3):** the title is "SpotOn: distance-domain actuation on QNX", and `conveyor` and `real-time` were added to Built with. The description (`docs/devpost.md`) includes the sorter scene, *Why QNX* and the codelab link. For the drone's targets it summarises "6 of 7 met; the remaining one is structurally out of reach because of the assumed valve jitter".
  - **The source of the valve lag (option A of 0.14):** the README's *Assumptions* cites the TeeJet DynaJet HF data sheet (DS116280-12, 6–12 ms) and Rahimi Azghadi et al. 2025 (*Computers and Electronics in Agriculture* 235, 110365, solenoid actuation 21.53 ms, standard deviation 1.70 ms). 60/40 ms is a slower, conservative assumption compared with these.
  - **The codelab (`codelab/`):** a resource manager that makes a single `/dev/valve` (`valve.c`, 169 lines), a client (`valvectl.c`), and a `README.md`. The steps are `resmgr_attach`, `io_write`/`io_read`, a custom `devctl`, the fail-safe of `io_close_ocb`, and permissions.
    - `<sys/iofunc.h>` must be included before `<sys/dispatch.h>` for the handler's OCB argument to become `iofunc_ocb_t`. In the opposite order it is `void *`, and compilation stops at `ocb->offset`.
    - We followed it on the QNX 8.0 guest like a reader, with `scp` and `ssh`, and the output in the README was copied from that session. For the aarch64 build (`qcc -Vgcc_ntoaarch64le`) we confirmed only that it builds.
    - If you send commands all at once, the `sudo` running in the foreground passes the input left in the terminal to its own command, and the commands after it are not run. We did step 5 again, waiting for each command to finish.
    - If you start a second driver on the same path, it attaches without an error and the new driver answers. The old driver keeps running. `slay` asks when several processes have the same name (`-f` turns this off). Both are in the README's troubleshooting table.
  - **The experiment runner starts a run when the host is idle (`--max-busy`, default 0.5).** If the CPU use measured over 3 s from `/proc/stat` exceeds the limit, it waits, measuring again every 10 s. The load average cannot be used. QEMU's virtual CPUs wake up at 1 kHz, so even when the CPU is 94 % idle the load average is near 7. This PC is shared with other work, so the gate reduces interference but cannot prevent it.
  - **The sorter experiments S1–S4 (QNX guest, commit `09554bc`):** 31 runs (21 of S1–S3, 10 of S4), and all passed the test-bench checks, so there is no discarded run. All 7 targets were met (`docs/RESULTS.md`). `full` ejected 726 of 728 defects (99.7 %), and in the same runs `time` ejected 95.2 % and `distance` 73.1 %. The 2 that `full` missed came from a run in which another job held the host and the guest stopped for 1.8 s (S1-const1-s3). By the rule (a run that passed the checks is kept whatever its result) we included it in the mean and wrote it separately in RESULTS. For S4 kill, the driver closed the nozzles as soon as the scheduler's connection closed (0 ms over the window), and for hang the watchdog closed 20.0–27.8 ms after the last message (limit 30 ms; in one run the window was exceeded by 19 ms). There were 0 safety-invariant violations. The batch took 32 minutes, 13 of which were spent waiting for the host to become idle.
  - **The batch we first started was stopped.** We stopped the batch started at commit `f915931` (SIGINT) after two runs, when we found the load-average gate was useless. To have every run come from one commit, we left those two runs out of the results (kept outside the repository).
  - **Drone check flight (re-confirmation of the §10 risk table):** we flew `E1-const5-s1` again on commit `09554bc`, which added the sorter. `full` 69/69 (the published flight was also 69/69; edge p95 8.15 cm against 8.67 cm), `time` 64/69 (65/69), `distance` 11/69 (34/69). This flight ran the lane at 5.34 m/s. It is faster than the 39 published const5 flights (5.12–5.24 m/s), and `distance`'s lead is for 5.0 m/s, so its edges were late by a median of 17.5 cm (12.1 cm in the published flights). It is for checking, and we did not put it in the results table (*A check flight on the sorter's commit* in `docs/RESULTS.md`). The QNX code and the drone's configuration values are unchanged.
- 0.16 (2026-12-09): A new demo video that shows both scenes.
  - **The video (this changes §13.2):** we made a 2:54 video (174 s, 1920x1080, 24 fps, no sound, English captions) with HyperFrames. The scenes, the captions and the sources of the figures are in `docs/video/script.md`. The problem and the three trigger modes are animations. The drone scene and the fault scene are the Rerun replay screens of recorded flights (cut from the replay video of 0.13) and the output printed on the guest terminal during the same flights, and the sorter scene draws the recording of run S3-stop2-s2 (commit `09554bc`) at half speed. The replay screens carry the text "replay ..., not a result". We used only the result figures of the README *Results at a glance*, and put in no operating-system timing figures and no comparison with another operating system. The video project is outside the repository.
  - **We corrected the "in the video" column of the README's evidence table** to the times of the new video. We also put times in the four rows that had been empty (`devctl`, the 1 ms pulse, the driver's watchdog pulse, io-sock UDP).
  - `docs/video/shots.md` remains as a filming plan, and we noted that the new video replays the flights of scenes 3 and 4 of that plan.
- 0.17 (2026-12-09): We put the demo video's HyperFrames project into the repository (`video/`; usage in `video/README.md`).
  - It changes the sentence of 0.16, "the video project is outside the repository". The aim is that someone else can edit the video from a clone and render it again.
  - What is in it: the scenes (`video/film/compositions/`), the captions and scene times (`video/tools/build_captions.py` writes `captions.html` and `index.html`), the data of the sorter scene (`sorter_run.js`, which `video/tools/export_sorter.py` extracts from the recording of run S3-stop2-s2), four clips of the drone and fault scenes (cut from the replay video of 0.13, about 51 MB), and `video/tools/verify.sh`, which checks a rendered video. HyperFrames is pinned to 0.10.25, and `npm run render` renders with the same settings as the published video (24 fps, `--quality delivery`).
  - We wrote the video rules (under 3 minutes, English, no logos or music, result figures only from the README *Results at a glance*, no operating-system timing figures and no comparison with another operating system, *simulation* and *assumption* marked, replay screens marked as not results) in `video/README.md`.
  - Check: we cloned commit `89e6218` afresh and ran `npm ci`, `npm run check` (0 errors; the warnings are the same as those written in `video/REVIEW.md`) and `npm run render` (3 min 19 s). Of 4,176 frames, 3,287 are bit-identical to the published video, and the other 889 differ by a few levels per pixel in the three scenes drawn with canvas (the three trigger modes, the two scenes, the sorter) (PSNR 48.7 dB or higher).
- 0.18 (2026-12-09): The Korean documents were translated to English (`docs/SPEC.md`, `docs/progress/`, `AGENTS.md`, `PROMPT.md`). No figure, command or section number changed.
- 0.19 (2026-12-12): The demo video's replays are drawn in 3D from the records.
  - The drone scene, the first 20 s of the fault scene, the sorter scene and the two panels of the overview are now 3D scale models (Three.js 0.160.0) drawn from the records of the runs they show, as a function of the run's time. `video/tools/export_drone.py` exports the two flights with the evaluator (the true path, the field, the detections, each valve's open intervals and where the spray landed, the failsafe state) together with the guest terminal output captured during the same flights, put on the PX4 clock. The sorter scene still draws `sorter_run.js`.
  - It changes the sentence of 0.16, "the drone scene and the fault scene are the Rerun replay screens of recorded flights", and the clips of 0.17: the four clips cut from the replay video of 0.13 are removed from `video/`.
  - Captions, scene times and the figures on screen did not change, so the times in the README's evidence table still hold. The checks and the render are in `video/REVIEW.md`.
- 0.20 (2026-12-12): The demo video is narrated.
  - A synthetic voice (ElevenLabs' text-to-speech API, the model `eleven_v4`, the premade voice River) says every caption word for word; nobody recorded it, and there is still no music. `video/tools/make_voice.py` makes the narration from `video/voice/voice.json` and times the captions to the words (`video/voice/times.json`); `video/tools/build_captions.py` puts one audio clip per scene in the film.
  - Spoken, some scenes needed more time than their captions did. Pauses inside a sentence are shortened (only silence is cut) and a scene is spoken up to 15 % faster where it has to be; the drone, overview, results and why-QNX scenes are longer and the problem, architecture, fault and end scenes shorter. The film is 2:57 (177 s) instead of 2:54. Caption texts and the figures on screen did not change.
  - The new scene times are in `docs/video/script.md` and `video/film/SPEC.md`. The README's evidence table and its link still describe the published video until a new upload. The checks and the render are in `video/REVIEW.md`.
  - The narrated film is on YouTube since 2026-12-12 (https://youtu.be/98Hl1IZbfvo). The README's link and the *in the video* times of its evidence table, `docs/devpost.md` and `docs/video/shots.md` now point at it.
