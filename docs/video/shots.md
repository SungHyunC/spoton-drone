# Recording plan, scene by scene

This was the plan for recording the demo video as screen recordings with a narration.
For each scene it gives the screen layout, the command that puts it on the screen, what
has to be readable in the picture, and the seconds the plan gave it. The video as made
is described in [`script.md`](script.md): it shows the flights of scenes 3 and 4 below,
recorded with these commands and drawn in 3D from their records, beside the guest
terminal output captured during the same flights (at 1:06 and 1:44 in the video), and
draws the other parts as animations. The times in the headings below are those of the
plan, not of the video.

Record the desktop at 1920x1080 and 30 frames per second (OBS). Terminals: dark theme,
font 18 pt or larger, 100 columns or fewer. Record every scene as its own take and cut
afterwards; the flights last longer than their scenes.

The times and the terminal lines below are from test takes of the scene scripts on our
PC (two of the faults scene, one of the speed-step scene, without a viewer). Times in a
flight are minutes and seconds after its command was started; expect them within a few
seconds. The speed-step scene was flown twice more with the viewer window open: the
picture arrived as the flight went, and both flights passed the checks of the test bed.

## Before recording

In WSL, in the repository (the *Build and run* section of the README has been followed
once):

```sh
source host/.venv/bin/activate && export PYTHONPATH=host
scripts/run_qnx_vm.sh start      # the guest
scripts/deploy_qnx.sh            # binaries and configuration
scripts/qnx_ctl.sh start         # boom, spraysched and bridge under SLM
python -m spoton.clockcheck      # must end with "clock check: PASS"
taskset -c 0-3 rerun &           # the viewer, for scenes 3 and 4, on four cores (see below)
```

The flights of scenes 3 and 4 go to `experiments/runs_video/`, which is not in git.
They are material for the video, not results.

Start the viewer before a flight: the flight sends its picture to a viewer that is
already running. Without one the flight still runs to its end, but nothing is shown and
the picture is lost. For a rehearsal without the viewer, add `--rerun save` to the
scene command; the recordings are then written into the run directory.

On our PC the viewer in WSL has no GPU to draw with. It uses a software rasterizer (it
says so at the top left) and, left to itself, keeps several CPU cores busy that the
guest's virtual CPUs then have to wait for. A test take with the viewer running freely
still passed both checks of the test bed, but the scheduler counted many times more
late ticks in it than in a flight without a viewer (*executor overruns* in the status
panel). With the viewer confined to four of the sixteen cores, as above, the picture
was the same and that count fell to about a twentieth. The counters of the status
panel count from the start of the guest's processes (`scripts/qnx_ctl.sh start`).

When a flight starts, the field map of the viewer shows the whole field at once. In a
viewer window 1600 pixels wide one metre was about 14 pixels, and the strip of one mode,
0.14 m wide, about two: too small to see whether a green strip lies on a weed. For
scenes 3 and 4, zoom the map by hand until about 15 m of a lane fill its width (the `?`
at the top right of the view lists its mouse controls). Do it when the map of the flight
is on the screen: every flight sends the layout again, and the first lane begins about
half a minute after PX4 has started. The map does not follow the vehicle. At that zoom
the vehicle crosses the picture in two to five seconds; the strips it has sprayed stay.

Scenes 3 and 4 can also be made from recordings. Fly with `--rerun save`, open the two
recordings with `rerun <run directory>/*.rrd`, zoom, and play them back. Capture the
guest terminal during the flight and lay it beside the replay in the edit. A line of the
edge stream begins with the guest's time; the time line of the recordings, `px4_time`,
is the autopilot's. `edges.csv` of the run has both times for every edge (`qnx_ns` and
`px4_us_est`), which gives the offset between the two clocks. A video made this way is a
replay, and its picture must say so.

## Scenes

### 1. The problem (0:00-0:12, 12 s)

- **Layout:** one image, full screen.
- **Show:** a title card with the project name for 3 s, then `docs/media/sprayanim.gif`
  from its start (it loops; one pass is enough).
- **Must be readable:** the three panels of the animation with their mode names, and the
  spray of the timer mode landing beside the weeds.
- **Command:** none (open the file in an image viewer or a browser).

### 2. Architecture (0:12-0:35, 23 s)

- **Layout:** one image, full screen.
- **Show:** `docs/media/architecture.png`.
- **Must be readable:** the titles of the two boxes ("Host PC" and "QNX 8.0 guest"), and
  the names `bridge`, `spraysched` and `boom` with `/dev/boom`.
- **Command:** none.

### 3. A flight with a speed step (0:35-1:20, 45 s)

- **Layout:** the Rerun viewer on the left two thirds of the screen. On the right, two
  terminals, one above the other: the guest's edge stream on top, the flight below.
- **Commands:**
  1. top right: `scripts/demo_scene_guest.sh` (thread list, then the live edge stream of
     `/dev/boom/events`; Ctrl-C ends it);
  2. bottom right: `scripts/demo_scene_run.sh` (profile `step7to3`, shown live in the
     viewer).
- **What happens when:**

  | after the start | what |
  |---|---|
  | 0:00 | bottom terminal: the run's name, then the check of the guest's clock |
  | 0:07 | PX4 has started; take-off and the flight to the field follow |
  | 0:38 to 1:01 | first lane. The first valve edges come at 0:40. The vehicle flies at 7 m/s until 0:46 and brakes to 3 m/s within about a second |
  | 1:10 to 1:33 | second lane, braking at 1:18 |
  | 1:43 to 2:05 | third lane, braking at 1:50 |
  | 2:19 | bottom terminal: `PX4 stopped`, then one line with the hits of the three modes |

- **Must be readable:**
  - in the viewer's field map, zoomed in (see *Before recording*): the weeds and the
    three coloured strips, green on the weeds;
  - in the speed plot: the step from 7 to 3 m/s;
  - in the top terminal: lines of the edge stream scrolling while the valves switch.
    A line reads `24134.949120 bank 0 nozzle 0 ON  cause PLAN window 1 s 24.716`: the
    guest's time, the valve bank (0 `full`, 1 `distance`, 2 `time`), the nozzle, the
    new state, why it switched, the number of the window and its place along the
    track in metres.
- **Take:** use the first lane from just before the first strips appear to some
  seconds after the braking, about 20 s, and the same part of another lane. The last
  line of the bottom terminal gives the hits of the three modes in this flight (67, 8
  and 45 of 69 in the test take); it may be shown, but the narration uses the README's
  numbers. For the zoomed map: the vehicle brakes three fifths of the way into each
  lane, 48 m of the field's 80 m from the end where it enters. The first and third
  lanes begin at the south end, on the left of the map, the second at the north end.

### 4. Faults (1:20-2:05, 45 s: four clips of about 11 s)

- **Layout:** as in scene 3.
- **Commands:**
  1. top right: `scripts/demo_scene_guest.sh` (leave it running from scene 3, or start
     it again);
  2. bottom right: `scripts/demo_scene_faults.sh`: one flight at 5 m/s with one fault a
     third of the way into each lane, and at the end the lines that SLM and the three
     processes logged on the guest during the flight;
  3. after the flight, in the bottom terminal: `scripts/qnx_perms_demo.sh`.
- **What happens when:**

  | after the start | what |
  |---|---|
  | 0:41 | first valve edges, first lane |
  | 0:45 | the scheduler is killed |
  | 1:17 | second lane: the valve driver is killed |
  | 1:47 | third lane: the detector is killed |
  | 2:13 | `PX4 stopped`, the hits of the three modes (51, 14 to 19, and 46 to 47 of 69 in the test takes), then the guest's log |

- **Must be readable:**
  - clip 1, the scheduler is killed: in the edge stream, `OFF` lines with cause
    `CTRL_GONE` (four in the test takes). Half a second later `ON` lines with cause
    `PLAN` follow, and their window numbers begin again at 1: this is the restarted
    scheduler.
  - clip 2, the valve driver is killed: the edge stream prints `read: No such process`
    and `--- the edge stream ended: the valve driver went away. Opening it again.` Its
    next lines are `OFF` with cause `RESTART` (the new driver closes the valves it
    found open), then `ON` with cause `RESTART` (the scheduler opens again what its
    plan wants), then `PLAN` as before.
  - clip 3, the detector is killed: the viewer's status panel shows the failsafe
    `DET_STALE`, and the edge stream stands still for the rest of the lane.
  - the guest's log at the end of the flight (nine lines in a test take), among them:

    ```
    boom: the controller is gone with valves open (0xc 0x0 0xc): closing
    slm: Component 'spraysched' (pid 15577109) terminated by uncaught signal 9
    spraysched: ready: tick 1000 us, exec priority 60, 4 nozzles, uid 802 gid 801
    bridge: det_rx: scheduler is back, run repeated to it
    slm: Component 'boom' (pid 15638544) terminated by uncaught signal 9
    boom: outputs were left open (0xb 0x8 0xb): closing
    boom: ready: 4 nozzles, watchdog 50 ms, uid 801 gid 801, start #23
    ```

  - clip 4, `scripts/qnx_perms_demo.sh`: the listing of `/dev/boom` with its owners and
    modes, and the table of attempts: `spraysched 802:801 ... allowed` for opening and
    closing a nozzle, `bridge 803:802 ... allowed` for reading the edge stream and
    `DENIED` for opening a nozzle and for the all-off command, and three times `DENIED`
    for another user.
- **Take:** one flight gives clips 1 to 3. Cut each clip around the moment of its fault.
  For the zoomed map: in one test take the faults came 31, 35 and 28 m into the first,
  second and third lane.

### 5. Results (2:05-2:33, 28 s)

- **Layout:** one image at a time, full screen.
- **Show:** `experiments/summary/hit_rate.png` for about 18 s, then
  `docs/media/spraymap.png` for about 10 s.
- **Must be readable:** the three bars per speed profile with the legend, and the axis
  label in percent.
- **Command:** none.

### 6. QNX evidence and the repository (2:33-2:50, 17 s)

- **Layout:** the README's *QNX evidence* table (browser) on the left half, a terminal on
  the right half; for the last 4 s the repository URL, full screen.
- **Command:** `scripts/qnx_ctl.sh threads` in the terminal.
- **Must be readable:** in the thread list, the thread names with their priorities and
  policies (`exec 60f`, `tel_rx 50f`, `det_rx 30s`), and the three user ids of the
  processes (801, 802, 803) in `scripts/qnx_ctl.sh status` if there is room.

## After each take

- [ ] The guest terminal is in the picture whenever the system runs (scenes 3, 4, 6).
- [ ] The field map was zoomed in before the vehicle reached the field (scenes 3, 4).
- [ ] No counter of the status panel is zoomed in on or read out (see `script.md`).
- [ ] Nothing private is in the picture: other windows, notifications, the user name in
      a prompt or a path. The flight's terminal prints the full path of its run
      directory at the start and at the end.
- [ ] `scripts/demo_scene_guest.sh` was ended with Ctrl-C.
