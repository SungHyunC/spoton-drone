# Demo video source

The demo video ([YouTube](https://youtu.be/2QsVePLtRvc), 2:54, 1920x1080, 24 fps, no
sound) is rendered from this folder. It is a [HyperFrames](https://hyperframes.heygen.com)
project: every scene is an HTML page animated with GSAP, and the `hyperframes` command-line
tool plays the pages in headless Chrome and encodes the frames to MP4.

What the video shows and says, and where each number on screen comes from, is in
[`docs/video/script.md`](../docs/video/script.md). How the published render was checked is
in [`REVIEW.md`](REVIEW.md).

## Contents

```
package.json, package-lock.json  the HyperFrames CLI, pinned to 0.10.25, and the commands below
film/index.html                  the root timeline: which scene plays when, plus the captions
film/compositions/               one HTML file per scene, and captions.html
film/assets/data/                the three replayed records as data: sorter_run.js (run
                                 S3-stop2-s2), drone_run.js and faults_run.js (two flights)
film/assets/js/                  drawing code the scenes share: field3d.js and belt3d.js (the
                                 3D scale models), guestterm.js (the guest terminal), track.js
film/SPEC.md                     the shot list: scenes, times, what each has to show
film/AGENTS.md, film/CLAUDE.md   HyperFrames' notes for coding agents (from `hyperframes init`)
material/                        the guest terminal output captured during the two flights
tools/build_captions.py          captions and scene times; writes captions.html and index.html
tools/export_sorter.py           turns a recorded sorter run into the sorter scene's data
tools/export_drone.py            turns a recorded flight into the data of the drone and fault replays
tools/verify.sh                  checks a rendered MP4 and writes contact sheets
```

## Set up

You need Node.js 22.19 or newer, FFmpeg on the `PATH`, Python 3, and a connection to the
internet (the scenes load GSAP 3.15.0 and Three.js 0.160.0 from jsDelivr). Then, in this
folder:

```sh
npm ci
npx hyperframes doctor    # checks Node.js, FFmpeg and the Chrome that HyperFrames renders with
```

We ran every command with `HYPERFRAMES_NO_TELEMETRY=1` and `DO_NOT_TRACK=1` set in the
environment, which turns off HyperFrames' usage reports.

## Commands

All from this folder:

| command | what it does |
|---|---|
| `npm run preview` | opens HyperFrames Studio in the browser to play and scrub the film |
| `npm run check` | lint, runtime and layout checks over the whole timeline |
| `npx hyperframes snapshot film --at 30,93` | PNG frames at those seconds, under `film/.hyperframes/` |
| `npm run render` | renders `out/spoton_demo.mp4` with the settings of the published video (24 fps, `--quality delivery`); about 3.5 minutes with 2 workers on an 8-core desktop |
| `bash tools/verify.sh out/spoton_demo.mp4 out/verify` | stream facts, black and frozen stretches, contact sheets |

`out/`, `node_modules/` and `film/.hyperframes/` are not tracked by git.

## How the film is put together

- **Captions and scene times** are in `tools/build_captions.py` (`CAPS` and `SCENES`).
  Change them there and run `python tools/build_captions.py`: it rewrites
  `film/compositions/captions.html` and the scene list in `film/index.html`, so do not edit
  those two by hand. It stops on a caption shorter than 0.5 s + 0.3 s per word, on
  captions that overlap and on gaps between scenes.
- **A scene** is `film/compositions/<scene>.html` with its own GSAP timeline, registered in
  `window.__timelines`. Times inside a scene count from the start of that scene.
- **The replays are drawn from records.** The drone, sorter and fault scenes and the two
  panels of the overview draw recorded runs as 3D scale models (`field3d.js`, `belt3d.js`,
  with Three.js) as a function of the run's time. Places, times and outcomes come from the
  record. The camera's path is set by hand in each scene, and what else is a display
  convention rather than data (such as the shapes of the machines and the three valve banks
  drawn side by side) is listed at the top of each file.
- **The sorter scene** draws run S3-stop2-s2 (commit `09554bc`) from
  `film/assets/data/sorter_run.js`. `tools/export_sorter.py` exported it from the run's
  record with the repository's evaluator; `sorter_run.js` is that JSON assigned to
  `window.SORTER_RUN`. The record itself is not in the repository (`experiments/runs_sorter/`
  is ignored by git).
- **The drone and fault scenes** draw two flights recorded with `scripts/demo_scene_run.sh`
  and `scripts/demo_scene_faults.sh` (in `experiments/runs_video/`, ignored by git; not
  results). `tools/export_drone.py` exported each from its record with the repository's
  evaluator: the vehicle's true path, the field, the detections, the valves' open intervals
  and where their spray landed, which weeds each bank covered and the failsafe state the
  guest reported. It also puts on the PX4 clock the guest terminal output that
  `scripts/demo_scene_guest.sh` captured during the same flight (`material/`); the scenes
  show its lines at the times they carry. From the repository root, with the repository's
  Python environment:

  ```sh
  RUNS=experiments/runs_video
  PYTHONPATH=host python video/tools/export_drone.py $RUNS/20261206-115256-step7to3-s1-video-run \
    --guest video/material/guest_run.txt --clip drone:63.708333:79.208333 \
    --clip scenes:67.708333:78.708333 --var DRONE_RUN --out video/film/assets/data/drone_run.js
  PYTHONPATH=host python video/tools/export_drone.py $RUNS/20261206-115525-const5-s1-video-faults \
    --guest video/material/guest_faults.txt --clip sched:37.0:44.5 --clip boom:68.5:75.5 \
    --clip det:99.3:104.8 --var FAULTS_RUN --out video/film/assets/data/faults_run.js
  ```

  A clip is `NAME:T0:T1` in PX4 seconds, the `px4_time` timeline of the run's Rerun
  recordings; the scenes play their clips at the recorded speed.

- **Fonts:** the scenes use Inter and JetBrains Mono. HyperFrames embeds its own copies of
  both when it renders, so the picture does not depend on the fonts installed on the
  machine.

## Rules for the content

These come from the hackathon and from this repository. Keep them when you change the film:

- under 3 minutes, in English, public on YouTube;
- no third-party logos and no music: the film is silent and the captions carry the narration;
- result numbers only from the README's *Results at a glance*;
- no timing figures of the operating system and no comparison of QNX with another
  operating system (the hackathon's licence terms);
- the words *simulation* and *assumption* on screen, and every replay labelled as a
  replay, not a result.

## When the film changes

1. Render it, run `tools/verify.sh` and look at the contact sheets.
2. Update together: `docs/video/script.md` (scenes and captions with their times),
   `film/SPEC.md`, and the *in the video* column of the README's *QNX evidence* table.
3. A new upload has a new link: change it at the top of the README, in `docs/devpost.md`,
   and set the chapters in the YouTube description to the new scene times.

## Licence

The repository's MIT licence covers this folder. HyperFrames (Apache-2.0) is installed by
`npm ci`, and GSAP and Three.js (MIT) are loaded from jsDelivr when the film plays; none of
them is part of the repository.
