# AGENTS.md: SpotOn Drone working rules

This file holds the rules that an AI coding agent (Codex, Claude Code and so on) working in this repository follows in every session.
- The detailed design is in `docs/SPEC.md`. Read the relevant section before you work.
- Claude Code loads this file through `CLAUDE.md`.

## The project in one line
So that an agricultural drone sprays **only over weeds**, **QNX 8.0 schedules by distance and exactly executes** the moments at which the nozzles open and close.
- The drone is a PX4 SIH simulation.
- The field, the camera and the weed detection run on the host PC (GPU).
- Spray control is done by QNX 8.0 on QEMU/KVM.
- The entry is in the **Robotics & Medical** category of the QNX Global Hackathon 2026.

## Absolute rules (breaking one means disqualification or a lower score)
1. **It must run on QNX 8.0.**
   - The target is a QNX 8.0 x86_64 guest on QEMU/KVM. Use either the SDP's `mkqnximage` image or QSTI (SPEC §4.0).
   - The spray scheduler, the valve driver and the bridge must run on QNX.
2. **Deadline:** 2026-12-16 04:00 KST. The real goal is to submit on the night of 12/15.
3. **Licence rule:** the judges asked us "not to include any evaluation or comparison of the performance or features of the software QNX provides (the RTOS and middleware)".
   - Do not compare Linux and QNX.
   - Do not benchmark the latency of QNX itself.
   - Compare **only our own algorithms with each other** (`time`, `distance`, `full`, SPEC §7.3).
   - Report figures **only as SpotOn's own metrics**.
4. **Repository:**
   - Use an open-source licence (MIT) in a new public repository.
   - Do not commit the QNX SDP, licence files, VM images (QSTI included), or any file under `~/qnx800`.
   - If a dataset is used, check its licence and state the source in the README.
5. **What the README (English) must contain:**
   - The QNX version (8.0), the target (a QEMU/KVM x86_64 guest and how its image was made), the toolchain (SDP 8.0 `qcc -Vgcc_ntox86_64`)
   - How to build and run
   - A "QNX evidence" section: a list of the files and functions that use QNX features
6. **Demo video:** under 3 minutes, public on YouTube.
7. **Honesty:**
   - The valve lag and the chemical fall model are assumptions. If you looked for a source and checked it yourself, cite it; if not, write "assumption" in the README.
   - Do not present simulation results as if they were results from real equipment.
   - Report a figure that fell short of its target as it is.

## How to work
- **Work in milestones.** Follow `docs/SPEC.md` §11.
  - When each milestone ends, stop and report in Korean: what was done, the evidence (commands and output), the remaining risks, the next steps.
  - Also keep the content of the report in `docs/progress/Mx.md`.
- **Ask the user first about:**
  - `sudo`/`apt` installation, driver installation, network or firewall changes, system setting changes
  - Adding a large dependency
- **What the user does personally:** logging in to a QNX account, the licence, installing QNX Software Center. The agent does not do these on their behalf.
- **Commits:** make a small commit for each unit of work, with the message in English. Always commit when a gate is passed. Push only when the user asks. Do not commit secrets or licence files.
- **Language:** write code, comments, the README and commits in **English** (the judges read them). Talk with the user in **Korean**.
- **If stuck, report within 30 minutes.** Do not keep repeating the same method; propose switching to an alternative from `docs/SPEC.md` §12.
- **Duplicate check:** run `scripts/dupcheck.sh` once a day, and report any new similar project that has appeared.

## Environment
- **PC:** **WSL2 Ubuntu 24.04** on Windows 11 (distribution name `Ubuntu-24.04`, systemd on, `/dev/kvm` present). AMD Ryzen 7 7800X3D, NVIDIA RTX 4070 Ti Super (16 GB)
  - The repository is on the Windows side (`/mnt/c/Users/.../spoton-kit/spoton-kit`), and building and running are all done inside WSL.
  - `qemu-system-x86`, `libvirt` (`virbr0` 192.168.122.1), `sshpass` and `bridge-utils` are installed. The user belongs to the `kvm` and `libvirt` groups.
- **QNX SDP 8.0:** installed in `~/qnx800` inside WSL. In the shell, run `source ~/qnx800/qnxsdp-env.sh` and then build with `qcc -Vgcc_ntox86_64`.
  - The agent installed it on 2026-12-06 at the user's request (a one-off exception to the rule "what the user does personally" above). The procedure is in `scripts/qnx_sdp_install.sh` and `docs/progress/M0.md`.
  - QNX Software Center is in `~/qnx/qnxsoftwarecenter`, and the licence is in `~/.qnx/license` (non-commercial). Both are outside the repository.
  - If the declaration of a QNX-specific function is not visible, use `-std=gnu11` or `-D_QNX_SOURCE`.
  - `qnxsdp-env.sh` clears `PYTHONPATH`. When you use `python -m spoton...` in the same shell, source it in a subshell (the README's `(source ~/qnx800/qnxsdp-env.sh && make -C qnx)`). The scripts load the SDP environment themselves.
- **QNX target:**
  - An x86_64 guest on QEMU/KVM (SPEC §4.0). The QSTI QEMU image is unpacked at `~/qnx800/images/qemu/qemu`. The image is not modified.
  - `scripts/run_qnx_vm.sh start` starts QEMU directly. It uses the same arguments as the SDP launcher (`mkqnximage --run`), minus the display device, with 4 vCPUs and the CPU model `host,+invtsc`.
  - The network uses libvirt's default bridge (`virbr0`). `allow virbr0` in `/etc/qemu/bridge.conf` and the setuid of `qemu-bridge-helper` are already set.
  - The host IP is `192.168.122.1`, and the guest IP is found from the libvirt DHCP lease and saved in `.guest_ip`.
  - sshd blocks root login. The scripts connect as `qnxuser`/`qnxuser` and do root work with `sudo -n` (`gssh`, `groot`, `gput` in `scripts/qnx_env.sh`).
  - The working directory is `/data/spoton`. The guest has no `date`, `ps` or `nice`. Use `pidin`, `slay`, `slm` and `slmctl`.
  - The guest's network stack (`io-sock`) runs at priority 21. Put the load that SpotOn has to withstand below it (`sched.cpuhog_prio`).
- **WSL2 warnings:**
  - If the distribution shuts down from idleness, the guest is switched off too. While you use the guest, keep one WSL session open.
  - When the distribution comes up again, `virbr0` remains and the libvirt default network does not start. As root, run `ip link delete virbr0 type bridge` and then `virsh -c qemu:///system net-start default`.
  - The host's `CLOCK_MONOTONIC` wanders by a few percent because two time services adjust it in opposite directions. The test bench does not use this clock (the README's "Test bed clocks").
    - The PX4 pacing and the recorder's times are `CLOCK_MONOTONIC_RAW`. In host code, a time that enters a result is taken with `hostclock.steady_ns()`.
    - The guest must be started with `-cpu host,+invtsc` for its clock speed to be right (the default of `scripts/run_qnx_vm.sh`). The guest's `pidin info` must show the host's TSC frequency (4199 MHz on this PC).
    - Before a flight, `python -m spoton.clockcheck` checks the guest clock (200 ppm), and after the flight the evaluator checks the PX4 clock (`timing.clocks`).
    - The post-flight check looks from 66 s before the first edge (the interval the bridge's clock alignment remembers) to the last edge. If the first `TIMESYNC` of the recording is later than that, it starts from there. Only complete 0.5 s blocks are judged (SPEC change history 0.9).
  - The bridge aligns the clock with the floor of one-way stamps. If the PX4 clock falls behind all at once, it cannot tell this from a slowed link and uses the old offset for 64 s.
    - PX4's simulation loop is sometimes held up by tens of ms within 10 s of start-up (observed values 28–78 ms). On the first start with a new build directory (no parameter file), going over 50 ms was frequent. The pacing patch (`sih_realtime_pacing.patch`) catches up on late steps and starts anew only when it falls more than 1 s behind.
    - If you change this patch or the clock alignment, verify it with a first-start flight: delete `build/px4_sitl_sih/rootfs/parameters*.bson`, fly, and look at `timing.clocks` and `timing.sched_clock_est_err_ms`.
  - The stamp of a PX4 message is the time of the sample, so the message may already be one step (4 ms) old when it leaves. The clock alignment (the bridge's `clocksync`, the evaluator's `ClockMap`) uses `TIMESYNC`, which is stamped at the moment of sending (SPEC §6.4, change history 0.6). The post-flight check also looks at whether `TIMESYNC` arrived.
- **Ground-truth frame:** the processes that convert the ground truth (latitude and longitude) into local coordinates (perception, recorder) all use the estimator's origin `GPS_GLOBAL_ORIGIN` through `mavio.TeeLink`. They do not compute the origin from `HOME_POSITION` (SPEC §6.5, change history 0.7). After the flight the evaluator checks whether the frames of the two processes were the same (`truth_frame`, limit 1.5 cm).
- **A flight that produces figures to be published:**
  - Fly on one commit with a clean working tree. If the tree is not clean, the recorder appends `-dirty` to the commit hash in `run.yaml` (except for `experiments/summary/` and `experiments/summary_sorter/`).
  - A flight that fails either of the two test-bench checks (clock, ground-truth frame) is discarded whatever its result and flown again (`scripts/run_experiments.py`).
  - While experiments are running, do not edit tracked files. Prepare the documents outside the repository (or in another working tree made with `git worktree`) and move them in afterwards.
  - Before each run, `run_experiments.py` waits until the host CPU use is below 50 % (`--max-busy`). This PC's load average is near 7 even when idle, because the vCPUs of the QEMU guest wake up at 1 kHz, so it is not used for the decision. If another job takes the CPU in the middle of a run, it shows up as telemetry failsafe and executor overrun.
- **Drone simulator:** the PX4 v1.18.0 SIH quadrotor (`~/PX4-Autopilot`). Gazebo is not used.
  - `scripts/px4_build.sh` fetches the tag, applies the three `third_party/px4/*.patch` files and builds.
  - This script builds after changing `VIRTUAL_ENV` to PX4's own venv (`~/.venvs/px4`). CMake picks the Python of the active virtual environment first, and the repository venv has no PX4 build packages, so configuration fails. PX4's Makefile deletes the build directory when configuration fails.
- **Host Python:** 3.12, the venv is `~/.venvs/spoton` (set with `SPOTON_VENV`; the default is `host/.venv`).
  - MAVSDK is pinned to `mavsdk<4`. The API is different from 4.0.
  - The connection URL is `udpin://0.0.0.0:14540`.
- **MAVLink C headers:** not put in the repository. `scripts/fetch_mavlink.sh` fetches a pinned commit into `third_party/mavlink/c_library_v2/`.

## Code rules
- **QNX side (`qnx/`)**
  - Use C11 and `-Wall -Wextra -Werror`.
  - On the executor path, no dynamic allocation and no blocking I/O.
  - Measure all time with `CLOCK_MONOTONIC`.
  - Write the planning core (`qnx/spraysched/plan.c`) as pure C with no QNX dependency, so that it can be unit-tested with host gcc.
- **Host side (`host/`)**
  - Use Python 3.10 or later, type hints and ruff.
  - Keep configuration values in one place, `config/spoton.yaml`.
- **Protocol:**
  - `qnx/common/spoton_proto.h` and `host/spoton/proto.py` always keep the same format.
  - Keep a test that checks the two agree (`tests/test_proto.py`).
- Coordinates and units follow `docs/SPEC.md` §6. Metres, seconds, the PX4 local NED frame.

## Directory structure (the goal)
```
AGENTS.md  CLAUDE.md  README.md  LICENSE
config/spoton.yaml          # all parameters
docs/SPEC.md  docs/progress/  docs/media/
qnx/common/                 # spoton_proto.h
qnx/bridge/                 # UDP → QNX messages
qnx/spraysched/             # plan.c (pure C) + executor (pulse timer)
qnx/boom/                   # the /dev/boom resource manager
qnx/tools/                  # cpuhog, boomctl, (spotsup if needed)
qnx/slm/                    # SLM configuration
host/spoton/                # mav_relay, mission, field, camera, perception, detector_*, recorder, evaluator, report, proto
third_party/                # mavlink c_library_v2 (headers), with licence files
scripts/                    # QNX VM start, PX4 start, deployment, demos, experiments, fault injection, dupcheck
data/fields/                # generated fields (large images excluded from git)
experiments/                # experiment settings, summary results (JSON/CSV/PNG). runs/ excluded from git
tests/                      # test_plan.c (host gcc), test_proto.py, scenarios
video/                      # the demo video's HyperFrames project (video/README.md)
```

## Frequently used commands
- Host tests: `make -C tests test lib`, `PYTHONPATH=host pytest -q tests` and `ruff check host tests scripts` (checked)
- Demo (host reference scheduler, for development): `scripts/run_demo.sh --profile const5 --target refsched` (checked)
- QNX build: `make -C qnx` (checked)
- Guest: `scripts/run_qnx_vm.sh start|stop|ip|status|console|ssh|root` (checked)
- Gates: `scripts/m0_gate.sh`, `scripts/m1_gate.py` (checked)
- Deployment: `scripts/deploy_qnx.sh [guest_ip] [--conf-only]` (checked)
- Start and state: `scripts/qnx_ctl.sh start [slm|sup] | stop | status | threads | log` (checked)
- Clock check: `PYTHONPATH=host python -m spoton.clockcheck [--seconds 20] [--no-guest]` (checked)
- Demo: `scripts/run_demo.sh --profile const5` (checked)
- Experiments: `scripts/run_experiments.py --suite core|faults|all` (`--target refsched` is for development, `--max-busy 0` turns off the wait for the CPU)
- Summary: `PYTHONPATH=host python -m spoton.report` (`experiments/summary/summary.md`: the tables, the error breakdown of `full`, the judgement of the SPEC §10.3 targets)
- Figures: `PYTHONPATH=host python -m spoton.spraymap <run>` (spray map), `PYTHONPATH=host python -m spoton.sprayanim <run>` (a GIF of one stretch) (checked)
- Fault injection: `scripts/fault.sh slay boom|spraysched`, `cpuhog`, `perception-kill`, `tel-drop <ms>`, `detflood <s>`
- Video scenes (`docs/video/shots.md`): `scripts/demo_scene_run.sh`, `scripts/demo_scene_faults.sh`, and `scripts/demo_scene_guest.sh` in a neighbouring terminal. Start the viewer with `taskset -c 0-3 rerun &` (on this PC's WSL it draws on the CPU, so pin it to four cores). To run without a viewer, add `--rerun save`. The recordings accumulate in `experiments/runs_video/` and are not results. (checked)
- Video rendering (`video/README.md`): in `video/`, `npm ci` and then `npm run check` and `npm run render` (`video/out/spoton_demo.mp4`, with the same settings as the published video). Change captions and scene times in `video/tools/build_captions.py` and run that script again (do not edit `captions.html` and the scene list of `index.html` by hand). Turn on `HYPERFRAMES_NO_TELEMETRY=1 DO_NOT_TRACK=1` when rendering. The video rules are in *Rules for the content* in `video/README.md`. (checked)
- Results of the host reference scheduler (`--target refsched`) are for development. Do not use them as product results in the README or the video.
- The codelab (`codelab/README.md`): `(source ~/qnx800/qnxsdp-env.sh && make -C codelab)`. Each step was checked on the guest. Start the driver as root.
  - If you send commands all at once to an interactive `ssh -tt` session, the `sudo` running in the foreground passes the input left in the terminal to its own command, and the commands after it are not run. Wait for each command to finish before sending the next.
- Documents: the top of the README (within 8 KB) is a summary. The tables and their interpretation are in `docs/RESULTS.md`, the clocks in `docs/CLOCKS.md`, and the whole QNX evidence table in `docs/QNX_EVIDENCE.md`. When you change a figure, change the README summary and `docs/RESULTS.md` together.
- The sorter scene (`docs/SORTER.md`, the same QNX binaries with `config/sorter.yaml`):
  - Switching the guest's configuration: `scripts/qnx_scene.sh sorter|drone`. See the guest's current configuration with `scripts/qnx_ctl.sh conf`. The runner does not fly with a guest whose configuration differs from the scene.
  - Demo: `scripts/run_demo.sh --config config/sorter.yaml --profile const2`
  - Experiments: `scripts/run_experiments.py --scene sorter --suite all` (S1–S4). The recordings accumulate in `experiments/runs_sorter/` and the summary in `experiments/summary_sorter/`. On the guest, it switches to the sorter configuration at the start and back to the drone configuration at the end.
  - Belt generation: `PYTHONPATH=host python -m spoton.belt_field --config config/sorter.yaml --name belt_s01 --seed 1`
