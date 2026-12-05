# Demo video script

Target length 2:50 (limit 3:00). English narration. Record with OBS at 1080p, large
terminal font. Every number in the narration is from the README's *Results* section,
which was written from `experiments/summary/summary.md` (54 flights on the QNX guest,
commit `49fb382`). If the experiments are flown again, change the numbers here to match
that file.

Do not show or say: any timing figure of the operating system, any comparison with
another operating system.

| time | screen | narration |
|---|---|---|
| 0:00-0:12 | Title card, then the animation `docs/media/sprayanim.gif`: the timer mode's spray landing beside the weeds | "A spray drone flies at up to seven metres per second. If a valve opens ten milliseconds late, the spray lands seven centimetres past the weed. SpotOn fixes the timing." |
| 0:12-0:35 | Architecture diagram from the README | "The drone is a PX4 quadrotor in simulation. The field, the camera and the weed detector run on the host PC. The spray control runs on QNX 8.0 in a QEMU guest: a bridge, a scheduler with a one millisecond tick, and a resource manager that presents the valves as files under /dev/boom." |
| 0:35-1:20 | Live run `scripts/run_demo.sh --profile step7to3 --rerun connect`; Rerun shows three coloured strips; ssh terminal on the guest with `boomctl events -n` scrolling | "Each detection becomes a window on the ground. Three trigger modes run at the same time on three valve banks. Red: a timer set once, when the weed is detected, from the speed at that moment. Orange: a fixed lead distance, tuned for five metres per second. Green: SpotOn, which predicts where the spray will land from the valve lag, the droplet drift and the current speed, every millisecond. Here the drone brakes from seven to three metres per second. The green strips stay on the weeds." |
| 1:20-2:05 | Guest terminal next to the Rerun view, four short clips | (1) `scripts/fault.sh slay-open spraysched`: "The scheduler is killed while it sprays. The valve driver sees its connection close and shuts every valve at once. SLM restarts the scheduler and spraying resumes. The windows it had planned are lost." (2) `scripts/fault.sh slay-open boom`: "The valve driver is killed. SLM restarts it, it finds the open valves in shared memory and closes them, and the scheduler carries on with its plan." (3) `scripts/fault.sh perception-kill`: "The detector stops. The scheduler finishes its windows and stays closed." (4) `scripts/qnx_perms_demo.sh`: "Only the scheduler's group may drive a valve. The bridge may read the edge log and nothing else." |
| 2:05-2:33 | `experiments/summary/hit_rate.png`, then `docs/media/spraymap.png` | "In eighteen simulated flights, SpotOn's full mode hit 98.9 percent of the weeds, the timer 79 percent and the fixed distance 25. All three used about 97 percent less spray than blanket spraying. With a CPU load below the executor's priority, every weed was still hit. One of our seven targets was missed: an edge error under five centimetres. The valve and drift models are assumptions, and all results are from simulation." |
| 2:33-2:50 | README "QNX evidence" table, `pidin` thread list, repository URL | "SpotOn uses a QNX resource manager with custom devctl commands, message passing, pulse timers, sporadic scheduling, non-root processes with path permissions, and SLM. The code is open source under the MIT licence." |

## Where the numbers come from

| in the narration | in the README (*Results*) |
|---|---|
| 98.9 percent | `full` hit 1,104 of 1,116 weeds in the 18 flights of E1 to E3 |
| 79 percent | `time` hit 878 of 1,116 (78.7 %) |
| 25 percent | `distance` hit 276 of 1,116 (24.7 %) |
| about 97 percent less spray | 96.2 % to 97.5 % less than blanket spraying of the same flight |
| every weed under CPU load | E4, design: 186 of 186 in three flights |
| one of seven targets missed | E1 edge error p95 7 to 10 cm against 5 cm |

What the fault clips show was measured in E6, E7 and E8: the killed scheduler lost the
four weeds it had planned but not yet sprayed (65 of 69 hit), the killed valve driver
cost one weed (68 of 69), and with the detector dead the `stop` fallback left the rest
of the field unsprayed (45 of 69).

## Shots to record on the guest

```sh
scripts/qnx_ctl.sh threads                  # pidin: thread priorities and policies
scripts/qnx_ctl.sh status                   # /dev/boom, the three users, SLM view
scripts/qnx_perms_demo.sh                   # who may do what with /dev/boom
scripts/run_qnx_vm.sh root /data/spoton/bin/boomctl events -n    # live edge stream
scripts/fault.sh slay-open spraysched       # during a flight
scripts/fault.sh slay-open boom             # during a flight
scripts/fault.sh perception-kill            # during a flight
scripts/qnx_ctl.sh log                      # SLM and the processes report the restarts
```

The status panel of the Rerun view shows counters that the scheduler keeps about itself
(for example *executor overruns*). They are SpotOn's self-diagnostics on a virtual test
bed. Do not read them out or present them as a property of the operating system.

## Checklist before upload

- [ ] Length under 3:00.
- [ ] A QNX terminal is visible while the system runs.
- [ ] Every number matches the README's *Results*.
- [ ] The words "simulation" and "assumption" are said.
- [ ] No timing figure of the operating system and no comparison with another one.
- [ ] YouTube visibility: public. Put the link at the top of the README.
