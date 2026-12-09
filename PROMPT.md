# SpotOn Drone build kit: usage and prompts

This file is **for a person to read and copy from**. The rules for agents are in `AGENTS.md`, and the design is in `docs/SPEC.md`.

## Contents of the kit
| File | Purpose |
|---|---|
| `AGENTS.md` | Rules for agents. Codex reads it automatically |
| `CLAUDE.md` | A single line, `@AGENTS.md`. It makes Claude Code read the same rules automatically |
| `docs/SPEC.md` | The detailed design: architecture, protocol, algorithms, safety, experiments, milestones, alternatives |
| `docs/progress/TEMPLATE.md` | The milestone report form |
| `scripts/dupcheck.sh` | The daily GitHub duplicate check (needs a `gh` login) |
| `.gitignore` | Keeps the QNX SDP, VM images and large data from being committed |
| `PROMPT.md` | This file |

---

## 0. Preparation (done by a person, 30–60 minutes)

### 1) Create the GitHub repository
- Create a new repository (for example `spoton-drone`). Make it empty, without a README or LICENSE.
- By the hackathon rules it must be a repository newly created during the period. You may start it private, but **it must be public before submission**.

### 2) Move the kit to the Ubuntu PC
Pick one of the two.
- **Move it as a zip:** move `spoton-kit.zip` to the PC by whatever way is convenient (USB, a cloud drive, scp), and then run the following.
  ```bash
  git clone https://github.com/<account>/spoton-drone.git && cd spoton-drone
  mkdir -p /tmp/kit && unzip -o ~/Downloads/spoton-kit.zip -d /tmp/kit
  cp -r /tmp/kit/spoton-kit/. .
  chmod +x scripts/dupcheck.sh
  git add -A && git commit -m "Add agent kit: rules, spec, prompts"
  ```
- **Push from the Mac first:** put the kit into the new repository and push, and then clone on the PC.

### 3) Install QNX SDP 8.0 (only you can do this)
- Create a myQNX account and get the free QNX Everywhere non-commercial licence.
- Install QNX Software Center (Linux), and then install SDP 8.0 into `~/qnx800`.
- From the same place, also install the Quick Start package for QEMU (`com.qnx.qnx800.quickstart.qemu`). It is the fastest way to bring up a QNX VM in M0.
- It is fine if you have not done it yet. In M0 the agent looks at the state of the PC and tells you what to do, step by step.

### 4) Prepare an agent CLI
- Prepare at least one of Claude Code (`@anthropic-ai/claude-code`) and the Codex CLI (`@openai/codex`).
- If you have both, it is good to have one do the implementation and the other the review (the cross review of §3).

### 5) Start
Run `claude` or `codex` in the repository root and paste the **kick-off prompt number 1** below.

### Operating tips
- **Session management:** use one session per milestone. When a gate is passed, close the session, and start the next milestone in a new session with the "continue" prompt followed by the prompt of that milestone. The cleaner the context, the fewer the mistakes.
- **Approval:** when the agent asks for `sudo` or `apt`, read the command and approve it. Handle the QNX login and licence screens yourself.
- **Terminals:** the QNX VM, PX4, the relay, perception and the recorder are long-running processes. Having the agent start them in split tmux windows makes the state easy to see.
- **Duplicate check:** run `scripts/dupcheck.sh` every morning. As of 2026-12-03 there were 0 spot-spraying repositories that used QNX.
- **Schedule:**
  - Feature freeze: Sun 12/13 12:00
  - Submission target: **Tue 12/15 22:00 KST**
  - Deadline: 12/16 04:00 KST

---

## 1. Kick-off prompt (M0: environment)

```text
You are the development agent of "SpotOn Drone", an entry in the QNX Global Hackathon 2026. The deadline is 2026-12-16 04:00 KST, and we submit by 12/15 22:00 KST.

1. Read AGENTS.md and docs/SPEC.md from beginning to end. When you have read them, summarise the project in 5 lines or fewer, and put anything you do not understand or that contradicts itself into a list of questions.
2. In this session do only Milestone 0 (SPEC §4.0, §11 M0). Do not start work on M1 or later.
3. First investigate this PC with read-only commands and show me a table.
   - Ubuntu version
   - CPU virtualisation and /dev/kvm
   - NVIDIA driver and GPU
   - Python, git, gh, docker, qemu, libvirt/virbr0
   - Whether ~/qnx800 exists and the qcc version
   - Whether PX4 is installed
   - Free disk space
4. If an installation or a configuration change is needed, propose the purpose and the exact commands together. Run them only after I approve, and do not use sudo on your own.
5. I do the QNX SDP installation, the myQNX login and the acceptance of the licence. If needed, tell me what I have to do, step by step, and wait.
6. Bring up the QNX guest first with method A of SPEC §4.0 (the QSTI QEMU package + mkqnximage --run). If it does not work within 30 minutes, report. Leave the commands actually used in scripts/run_qnx_vm.sh.
7. Try PX4 SIH in the order of SPEC §4.0 (source build → Docker → CI artifact .deb). Use only commands you have checked in the documentation, and write the URLs you checked in docs/progress/M0.md. For MAVSDK, follow the version warning of SPEC §4.0.
8. Create the repository skeleton.
   - The directory structure of AGENTS.md
   - An MIT LICENSE (the copyright holder is git config user.name)
   - .gitignore (add only the entries you need to the file in the kit)
   - config/spoton.yaml (SPEC §14)
   - host/.venv and a requirements file
9. When the 6 pieces of M0 gate evidence (SPEC §4.0) are gathered, write docs/progress/M0.md in the TEMPLATE.md form, commit, and stop. Then report in Korean: what was done, the evidence (a summary of commands and output), the VERIFY results, the remaining risks, the M1 plan.
```

---

## 2. Milestone prompts (in a new session, append them after "continue")

### M1: data path
```text
Carry out Milestone 1 (the data path). Relevant sections: SPEC §4.1, §4.2 (skeleton), §4.7, §5, §6, §11 M1.

Order:
1. Make host/spoton/mav_relay.py. It relays between the PX4 GCS link and the QNX guest, and has 2 tees. First check which port PX4 actually sends to (ss -ulpn, a packet capture).
2. Put the mavlink c_library_v2 in third_party/ and check its licence. Then build tel_rx of qnx/bridge.
   - MAVLink parsing
   - The SET_MESSAGE_INTERVAL request
   - Sending a 1 Hz HEARTBEAT
   - Clock offset estimate (§6.4)
3. Make the skeleton of qnx/spraysched. Do not build the executor yet.
   - name_attach
   - Handling TEL/DET/HB/CMD/GET_STATUS
   - The seqlock snapshot, the SPSC ring
4. Build det_rx and out_tx (STATUS only) of the bridge.
   - On the host side, make proto.py and a test sender (scripts/send_test_det.py).
   - Check with tests/test_proto.py that the C struct sizes and the Python formats agree.
5. Check that the ground-truth stream (HIL_STATE_QUATERNION) arrives. Leave the difference between the ground-truth position and the estimated position during hover as a number (§6.5).

When the gate (§11 M1) is passed, write docs/progress/M1.md, commit, stop and report.
```

### M2: timing core
```text
Carry out Milestone 2 (the timing core). Relevant sections: SPEC §4.2, §4.3, §7, §8 (1–4), §11 M2.

Order:
1. Make qnx/spraysched/plan.c and plan.h in C11 with no OS dependency.
   - Make tests/test_plan.c (the 8 tests of §7.6) pass with host gcc.
   - Confirm that the tests fail first, and then implement.
2. Make the qnx/boom resource manager.
   - /dev/boom/ctl (devctl), /dev/boom/0..3, /dev/boom/events
   - The shm virtual registers, the 50 ms watchdog
   - Also make qnx/tools/boomctl.
3. Make the spraysched executor.
   - The 1 ms pulse timer, consuming the SPSC ring, plan_step
   - devctl SET/KEEPALIVE, reconnecting to boom
   - Do not use malloc, printf or blocking I/O on this path.
4. Add sending EDGE to bridge out_tx, and make a minimal receiver on the host that writes edges.csv.
5. Make tests/scenario_const.py. While PX4 flies const5, inject fake weed DET messages and show that the edge positions QNX produced agree with the offline computation to within 2 cm.

When the gate is passed, write M2.md, commit and report.
```

### M3: end to end
```text
Carry out Milestone 3 (end to end). Relevant sections: SPEC §4.6, §4.8–§4.11, §10.2, §11 M3.

Order:
1. Make the field with host/spoton/field.py (fixed seed). Put the result in data/fields/demo01.
2. Make the perception path.
   - camera.py: render with the ground-truth pose and attach the estimated pose.
   - detector_hsv.py
   - perception.py: a separate process, sending DET/HB, Rerun logging
3. mission.py: profile flights (const3/5/7, step, ramp)
4. recorder.py (including the Rerun live view), evaluator.py (the plant model and all the metrics of §10.2), report.py
5. Make one command, scripts/run_demo.sh --profile const5, run PX4 → relay → perception → recorder → flight → evaluation to the end.

Gate:
- The metrics.json of one const5 run (three banks)
- hit_rate of full at least 0.9
- A Rerun screenshot

If the target is not met, report the cause split into perception error and timing error.
```

### M4: safety, QNX technology, experiments
```text
Carry out Milestone 4 (safety, QNX technology, experiments). Relevant sections: SPEC §4.3 (permissions), §4.4, §4.5, §8, §9, §10, §11 M4.

Order:
1. With the SLM configuration (qnx/slm/spoton-slm.xml), start boom → spraysched → bridge in that order and make them restart when they die.
   - Check the restart syntax in the SDP 8.0 SLM documentation and leave the URL.
   - If restart does not work, propose replacing it with spotsup.
2. Implement all the failsafes of §8 and make the evaluator check the invariant automatically.
3. Apply least privilege.
   - Run boom as non-root (procmgr_ability)
   - Path permissions 0660/0640
   - A log of the permission-denied demo
4. Make the fault-injection tools.
   - Change det_rx of the bridge to SCHED_SPORADIC.
   - qnx/tools/cpuhog (a time limit is mandatory)
   - detflood.py on the host
   - scripts/fault.sh: kill-boom, kill-sched, kill-bridge, kill-perception, cpuhog
5. Run E1–E8 with scripts/run_experiments.py --suite core and --suite faults, and leave JSON and figures in experiments/summary/.

Follow the reporting rules (SPEC §10.4). Do not write OS latency distributions or QNX performance figures anywhere. When the gate is passed, write M4.md, commit and report.
```

### M5: finish quality
```text
Carry out Milestone 5 (finish quality). Relevant sections: SPEC §9, §13.1, §11 M5.

1. Write README.md (English) following the outline of §13.1. Fill the QNX evidence table with real file:function entries, and check with grep that each item is really in that function.
2. Put the architecture figure (SVG/PNG) and the result figures in docs/media/.
3. Verify from a clean clone. Clone afresh into /tmp, check that the QNX build, the deployment and one demo run work with the README's steps alone, and leave the log.
4. If time is left, only propose the COULD items in the order NN detector → secpol → codelab draft. Proceed only after I approve.

The feature freeze is 12/13 12:00 KST. After that, only bug fixes and documents. When the gate is passed, write M5.md, commit and report.
```

### M6: video and submission preparation
```text
Carry out Milestone 6 (video and submission preparation). Relevant sections: SPEC §13.2–§13.4.

1. In docs/video/, write the video script (English, within 2:50) and a filming checklist for each scene. For each scene, write the screen layout, the commands to run, the metrics to show, the narration sentences and the expected seconds.
2. Make filming scripts scripts/demo_scene_*.sh that reproduce each scene with one command.
3. Write the Devpost description draft (English) in docs/devpost.md.
   - Inspiration / What it does / How we built it / Challenges / Accomplishments / What we learned / What's next
   - The Built with list
4. Check the submission checklist of §13.4 one item at a time for real, and report the result in a table.

I press the YouTube upload and the Devpost submit buttons.
```

---

## 3. Prompts for particular situations

### Continue (the first message of a new session)
```text
Read AGENTS.md and docs/SPEC.md. Then look at the latest report in docs/progress/ and git log -n 15. Summarise in 5 lines the current milestone, the gate items passed and the items left, and then continue from the items left.
```

### When stuck
```text
Sort out the problem that is blocking you now: the symptom, the reproduction command, what you have tried so far, 3 possible-cause hypotheses and how to check each.
Then find the matching alternative in SPEC §12, compare the time needed to switch and what is lost, and recommend one. Do not switch to the alternative before I choose.
```

### When a target is missed
```text
Do not hide the metrics that missed their targets; report them in a table (the target, the measured value, the number of runs).
Based on the logs, analyse the cause split into perception error and timing error, and give 2 improvement proposals with their expected effect and the time they need. If a target value has to be changed, leave the reason in docs/progress.
```

### Cross review (if it was built with Claude Code, give it to Codex, and the other way round)
```text
This repository is SpotOn Drone, an entry in the QNX 8.0 hackathon. Read AGENTS.md and docs/SPEC.md and review the recent changes (git log -p -n 10).
Do not modify anything; for each problem you find, report in a table the file:line, the evidence, the severity (high/medium/low) and how to fix it.

Look especially at:
1. Blocking calls, dynamic allocation, race conditions and priority-setting mistakes on the real-time path (executor, plan.c, boom devctl)
2. Mismatches between spoton_proto.h and proto.py, endianness, packing
3. Coordinate frames and signs (SPEC §6), unit mistakes
4. Paths on which the failsafe invariant (SPEC §8) could be broken
5. Expressions that break the licence rule (QNX performance figures, comparison with Linux), and files that must not be committed
```

### When a similar project appears
```text
Investigate the newly found repository <URL> from scripts/dupcheck.sh: its README, the date of its first commit, whether it uses QNX, its features.
Put what overlaps with our project and what differs in a table, and propose 3 points of difference to stress in the README and the video. If it is hard to judge, report only the facts.
```

### Check just before submission
```text
Do the check just before submission. If there is anything to fix, fix it after I approve.
1. Check the checklist of SPEC §13.4 one item at a time with real commands.
2. In git ls-files, look for files that must not be committed, such as the QNX SDP, VM images and licence keys.
3. In the README and all of docs, look for expressions such as 'latency', 'jitter', 'Linux' and 'faster than', and judge whether they break the licence rule.
4. Check that every link and command in the README really works.
5. Compare the numbers in the results table with the JSON in experiments/summary.
Report the result in a pass/fail table.
```

---

## 4. What a person does personally
- [ ] Create the GitHub repository (public before submission)
- [ ] Install QNX SDP 8.0 and the licence
- [ ] Read and approve the agent's sudo/apt requests
- [ ] Check the result of `scripts/dupcheck.sh` every day
- [ ] Record the video (OBS), the narration, and a public YouTube upload
- [ ] Write the Devpost entry and submit it (target 12/15 22:00 KST)
