# Demo video script

The demo video is 2:54 long (174 s, 1920x1080, 24 frames per second) and has no sound:
every line is a caption in the picture. It was made with HyperFrames, as HTML scenes
animated with GSAP and rendered to MP4; the replays are 3D scale models (Three.js) drawn
from the records of the runs they show. That project, with the data it draws, is in
[`video/`](../../video/README.md). This file lists what the video shows and says, and
where each part comes from.

What the video keeps to:

- Results only from the README's *Results at a glance*. Replays show one recorded run
  each and say so on screen: a replay, not a result.
- No timing figure of the operating system and no comparison with another operating
  system.
- The words *simulation* and *assumption* are on screen; no logos, no music.

## Scenes

| # | time | scene | on screen | from |
|---|---|---|---|---|
| 1 | 0:00-0:04.5 | Title | "SpotOn", *Distance-domain actuation on QNX 8.0*, *A spray drone and a conveyor sorter, in simulation*; a target passes a valve | animation |
| 2 | 0:04.5-0:22.5 | The problem | One track, a camera and a valve. A timer set when the target is seen hits it at constant speed; when the track slows, the jet lands before the target arrives | animation |
| 3 | 0:22.5-0:37.5 | Three trigger modes | Three lanes, the same detections, the same slowdown, one valve per mode: `time` (red) misses, `distance` (orange) is a little early, `full` (green) is on target | animation |
| 4 | 0:37.5-0:48.5 | Two scenes, one QNX core | The drone flight of scene 6 next to the sorter belt of scene 7 (the `full` bank only), both 3D replays, each with its assumed valve lag; `config/spoton.yaml` and `config/sorter.yaml` lead to the same three programs on the guest | drone flight of scene 6; sorter run of scene 7 |
| 5 | 0:48.5-1:06.5 | Architecture | The host PC (PX4 SIH or the belt simulator, camera and detector, recorder) and the QNX 8.0 guest (`bridge`, `spraysched`, `boom` under SLM), built up part by part, with the thread priorities and the links between them | README *Architecture* |
| 6 | 1:06.5-1:22 | Drone: a speed step | Replay of a recorded simulated flight that brakes from 7 to 3 m/s, drawn in 3D from its record (the drone, the weeds, the detections and where each valve's spray landed) and labelled as a replay and not a result; the true speed with the step marked; beside it the guest terminal as captured in that flight, line by line | `scripts/demo_scene_run.sh`, `scripts/demo_scene_guest.sh` ([`shots.md`](shots.md), scene 3); `video/tools/export_drone.py` |
| 7 | 1:22-1:44 | Sorter: the belt stops | Run S3-stop2-s2 (commit `09554bc`) drawn in 3D from its record at half speed, labelled as a replay and not a result: one belt per trigger mode with that run's counts, the belt speed with the stop marked, and the `/dev/boom` edge stream from the record | `experiments/runs_sorter/S3-stop2-s2`; `video/tools/export_sorter.py` |
| 8 | 1:44-2:11 | Faults and permissions | Replays of a recorded flight at 5 m/s with three faults, drawn in 3D from its record: the camera holds on the place where the first two faults hit, the record's events are named as they happen (`CTRL_GONE`, `RESTART`, the guest's `DET_STALE` failsafe), and weeds that `full` missed get a yellow ring; each beside the guest terminal as captured; then the permission check as captured on the guest, with the user and group IDs | `scripts/demo_scene_faults.sh`, `scripts/demo_scene_guest.sh`, `scripts/qnx_perms_demo.sh` ([`shots.md`](shots.md), scene 4); `video/tools/export_drone.py` |
| 9 | 2:11-2:31 | Results | *Results at a glance* as bars, the targets set before the runs, and the note that everything is simulated and the valve and spray models are assumptions | README *Results at a glance* |
| 10 | 2:31-2:47 | Why QNX | The close handler as the fail-safe, animated: the scheduler dies, the kernel closes its file, the driver shuts every valve. Then each QNX feature with its file and function, beside the guest's thread list as captured | README *QNX evidence*; `scripts/qnx_ctl.sh threads` |
| 11 | 2:47-2:54 | End card | The repository, the MIT licence, the codelab; *everything shown is a simulation* |  |

## Captions

Times are seconds in the video.

| from | to | caption |
|---|---|---|
| 4.8 | 10.3 | A camera sees a target. Further along the track, a valve must act as it passes. |
| 10.4 | 15.3 | A timer set when the target is seen is right at one speed only. |
| 15.5 | 22.3 | If the track slows after the target is seen, the timer fires too early and misses. |
| 22.8 | 28.4 | Three trigger modes run side by side, each on its own valve, with the same detections. |
| 28.5 | 32.9 | Red is a timer. Orange is a fixed lead, tuned for one speed. |
| 33.0 | 37.3 | Green is SpotOn: every millisecond, it predicts where the spray will land. |
| 37.8 | 43.8 | One QNX core, two scenes: a drone spraying weeds, and a sorter blowing defects off a belt. |
| 43.9 | 48.3 | The same three QNX programs run both. Only their configuration file differs. |
| 48.8 | 53.0 | Vehicle or belt, camera and detector are simulated on the host PC. |
| 53.1 | 59.6 | The control runs on QNX 8.0 in a QEMU guest: a bridge, and a scheduler with a 1 ms tick. |
| 59.7 | 65.2 | A resource manager presents the valves as files. SLM restarts any of the three that dies. |
| 66.8 | 71.6 | A recorded flight, replayed. Right: the valve edges as the QNX guest printed them. |
| 71.8 | 77.0 | The drone brakes from 7 to 3 m/s. The green strips stay on the weeds. |
| 77.2 | 81.8 | Each line: guest time, bank, nozzle, new state, cause, window, position. |
| 82.3 | 85.5 | On the belt, eight air jets blow defects off. |
| 85.6 | 88.8 | In this run the belt stops for two seconds. |
| 88.9 | 92.8 | As the belt slows and stops, the timer fires too early. |
| 92.9 | 95.5 | While the belt stands, no jet fires. |
| 95.6 | 99.4 | As it starts again, the timer fires too late. |
| 99.5 | 103.9 | SpotOn's jets follow the belt and blow off every defect in this stretch. |
| 104.3 | 111.3 | The scheduler is killed while it sprays. The valve driver sees its connection close and shuts every valve at once. |
| 111.6 | 118.3 | The valve driver is killed. SLM restarts it, and it closes the valves it finds open in shared memory. |
| 118.6 | 123.8 | The detector stops. The scheduler finishes its windows and stays closed. |
| 124.2 | 130.8 | Only the scheduler's group may drive a valve. The bridge may only read the edge log. |
| 131.3 | 136.9 | On the QNX guest, SpotOn hit 98.9 % of 1,116 weeds and 99.7 % of 728 defects. |
| 137.0 | 139.5 | Drone: 6 of 7 targets met. |
| 139.6 | 146.1 | The missed one, an edge error of at most 5 cm, is out of reach with our assumed valve jitter. |
| 146.2 | 150.8 | Sorter: all 7 met. Everything is simulated; valve and spray models are assumptions. |
| 151.3 | 158.4 | A valve cannot outlive its controller: when the scheduler dies, the kernel closes its file and the driver shuts the valves. |
| 158.6 | 165.4 | Resource manager, devctl, message passing, pulses, sporadic scheduling, path permissions and SLM: the README names the file and function for each. |

## Where the numbers come from

| on screen | in the README (*Results at a glance*) |
|---|---|
| drone: 18 runs, 1,116 weeds; `full` 98.9 %, `distance` 24.7 %, `time` 78.7 % | the drone row of the table |
| sorter: 21 runs, 728 defects; `full` 99.7 %, `distance` 73.1 %, `time` 95.2 % | the sorter row of the table |
| drone: 6 of 7 targets met; the missed one, edge error p95 at most 5 cm; 5 ms of assumed jitter, 4.9 cm at 5 m/s; the scheduler's share under 0.4 cm | *Targets set before the runs* |
| sorter: all 7 targets met; jet edge error p95 at most 1 cm, measured 0.27 to 0.35 cm | *Targets set before the runs* |

The other numbers on screen are settings, assumptions or one run's record, not results:
the speeds (7 to 3 m/s in the flight shown, 1 to 3 m/s on the belt), the speed the
`distance` mode's fixed lead is set for (`planner.v_nom_mps`: 5 m/s on the drone, 2 m/s
on the sorter), the assumed valve lags (60 / 40 ms on the drone, 4 / 3 ms on the
sorter), the scheduler's 1 ms tick, the thread priorities in the captured thread list,
the counters of the replayed sorter run, and the speeds and events read from the
replayed records.
