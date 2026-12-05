# Demo video script

Target length 2:50 (limit 3:00). English narration. Record with OBS at 1080p, large
terminal font. Every number in the narration must come from
`experiments/summary/summary.md` of the QNX runs. Fill the `<...>` fields from that
file and remove any sentence whose number is not there.

Do not show or say: any timing figure of the operating system, any comparison with
another operating system.

| time | screen | narration |
|---|---|---|
| 0:00-0:12 | Title card, then the Rerun view of a flight with the spray strips missing the weeds (bank `time`) | "A spray drone flies at up to seven metres per second. If a valve opens ten milliseconds late, the spray lands seven centimetres past the weed. SpotOn fixes the timing." |
| 0:12-0:35 | Architecture diagram from the README | "The drone is a PX4 quadrotor in simulation. The field, the camera and the weed detector run on the host PC. The spray control runs on QNX 8.0 in a QEMU guest: a bridge, a scheduler with a one millisecond tick, and a resource manager that presents the valves as files under /dev/boom." |
| 0:35-1:20 | Live run `scripts/run_demo.sh --profile step7to3 --rerun connect`; Rerun shows three coloured strips; ssh terminal on the guest with `boomctl events` scrolling | "Each detection becomes a window on the ground. Three trigger modes run at the same time on three valve banks. Grey: a fixed delay after the detection. Orange: open when the nozzle is over the weed. Green: SpotOn, which predicts where the spray will land from the valve lag, the droplet drift and the current speed. Here the drone brakes from seven to three metres per second. The green strips stay on the weeds." |
| 1:20-2:05 | Guest ssh terminal, four short clips | (1) `slay boom`: "The valve driver is killed. SLM restarts it, it finds the open valves in shared memory and closes them, and the scheduler carries on." (2) kill perception: "The detector stops. The scheduler finishes its windows and stays closed." (3) `cpuhog`: "A CPU load at a lower priority runs on the guest. The result is <same/changed: say what summary.md shows>." (4) `echo 1 > /dev/boom/0` as the bridge user: "Only the scheduler's group may drive a valve. Permission denied." |
| 2:05-2:30 | `hit_rate.png` and `center_err.png` | "Over <N> simulated flights, SpotOn's full mode hit <X> percent of the weeds at constant speed and <Y> percent when the speed changed. The fixed-time mode hit <Z> percent. Spray use was <S> percent below blanket spraying. The valve and drift models are assumptions, and all results are from simulation." |
| 2:30-2:50 | README "QNX evidence" table, `pidin` thread list, repository URL | "SpotOn uses a QNX resource manager with custom devctl commands, message passing, pulse timers, sporadic scheduling, non-root processes with path permissions, and SLM. The code is open source under the MIT licence." |

## Shots to record on the guest

```sh
scripts/qnx_ctl.sh threads          # pidin: thread priorities and policies
ssh root@<guest> ls -l /dev/boom    # owner, group, mode of the valve files
ssh root@<guest> /data/spoton/bin/boomctl events
scripts/fault.sh slay boom
```

## Checklist before upload

- [ ] Length under 3:00.
- [ ] A QNX terminal is visible while the system runs.
- [ ] Every number matches `experiments/summary/summary.md`.
- [ ] The words "simulation" and "assumption" are said.
- [ ] YouTube visibility: public.
