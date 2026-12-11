# Review: SpotOn demo film (HyperFrames)

Reviewed 2026-12-09 on the render first published at https://youtu.be/zzO64lg0NW0
(`out/spoton_demo.mp4`; `npm run render` uses the same settings). Two renders followed it
on YouTube: one made after PR #5 (2026-12-11, https://youtu.be/2QsVePLtRvc) and the
narrated one with the 3D replays (2026-12-12, https://youtu.be/98Hl1IZbfvo). What changed
each time and how it was checked is in the last three sections.

## The file

| | |
|---|---|
| length | 174.000 s (2:54), 4,176 frames |
| picture | 1920x1080, 24 fps, H.264 High, yuv420p, BT.709 |
| sound | none (no audio stream) |
| size | 62.0 MB, about 2.85 Mbit/s |
| render | HyperFrames 0.10.25, `--quality delivery --fps 24 --workers 2`, 3 min 34 s |

## The rules

| rule | how the film keeps it |
|---|---|
| under 3 minutes | 2:54 |
| shows the project running on the QNX target | guest terminal output captured in the replayed flights, the sorter run's `/dev/boom` edge stream, `scripts/qnx_perms_demo.sh` and the `pidin` thread list as captured on the QNX 8.0 guest |
| no third-party logos, no copyrighted music | no logos anywhere (QNX is named in text only); the film is silent |
| English | all text and captions |
| results only from README *Results at a glance* | every result number on screen was checked against README.md (commit 28cc4ae; the table did not change in 0897dce) |
| no OS timing figures, no comparison with another OS | none; the results footnote says so |
| *simulation* and *assumption* on screen | title, results footnote, caption 28, end card; "(assumed)" on every valve-lag figure |
| replays labelled as replays, not results | drone and fault footage: "Replay of a recorded simulated flight ... not a result"; sorter: "Replay of run S3-stop2-s2 ..., not a result"; scene 4 tags both as replays |

## Checks

- `hyperframes lint`: 0 errors. Two warnings kept: `timeline_track_too_dense` on
  `captions.html` (30 captions) and `faults.html` (7 timed parts).
- `hyperframes check`: warnings kept on purpose:
  - `film_silent`: the film has no sound by design (no music allowed, no narration).
  - `line_unread` on `#fa-term-b`: a 146-word terminal capture. The eight attempt rows
    inside it come in 0.45 s apart and the caption states the point.
  - `text_below_floor` (8 groups): terminal streams (16-19 px), code paths (19 px) and
    legends (20-26 px) are dense by design; every sentence a viewer must read is in a
    40 px caption.
- Fixed during the review: the architecture panels (a thread line wrapped, two arrow
  labels touched lines), text shown too briefly (problem labels, permissions note,
  results targets, why-QNX code reference and row highlights), still stretches over
  3 s (staged rows, a split reference line, `data-hold` on the last results line), an
  empty first frame, the contrast of dimmed terminal text, and the sorter header,
  which now says "Replay ..., not a result".

## Frames looked at

- Snapshots during the work at 0, 2.2, 16.5, 21, 27, 40, 45.5, 52, 55.5, 57, 61, 63,
  65.5, 70, 76, 85, 93, 107, 114, 121, 126.5, 128, 129, 141, 147, 147.6, 153, 156,
  160.5, 161, 163.2, 163.5, 166.8, 170 and 173.75 s.
- From the final MP4: the middle of every scene (2.2, 13.5, 30, 43, 57.5, 74, 93,
  117.5, 141, 159, 170.5 s), 0.1 s on each side of all ten cuts, and the same frames at
  360 px width (a phone in portrait).
- `blackdetect` finds no black frames; it marks three moments where 98 % of the
  picture is the dark ground: the architecture scene building up (48.5-50.5 s) and two
  0.125 s seams (53.0, 158.5 s).
- `freezedetect` (strict, -60 dB) marks reading holds where only small text fades in:
  the title, the architecture before the driver appears (55.6-59.5 s), the results
  targets, the why-QNX diagram and the end card. `hyperframes check` counts those
  fades as changes and passes them.

## Known limits

- The drone and fault footage is the earlier replay video's Rerun screen, cropped and
  scaled to 94 %. Its small viewer text is not meant to be read; the overlays point at
  what matters (the speed step, the failsafe row).
- The drone scene opens as the drone enters the field after its turn: for about 1.5 s
  the view shows bare ground past the field's edge and the guest prints no edges.
  That is the recorded flight, not a fault of the cut.
- Captions are burned in; there is no separate caption file.

## Rendered again from the repository

On 2026-12-09 the film was rendered again from a clean clone of commit 89e6218, with
`npm ci` and `npm run render` (3 min 19 s). 3,287 of the 4,176 frames are identical to
the published video, bit for bit. The other 889 are all in the three scenes that draw
on a canvas (the trigger modes, the two scenes side by side, the sorter) and differ by
a few levels per pixel: PSNR at least 48.7 dB, SSIM 0.9994 over the whole film. The
frames of the four replay clips and of every other scene are identical, so this is most
likely the GPU's canvas drawing, which is not exact to the bit from one run to the next.
`tools/verify.sh` on that render reports the same black and frozen stretches as above.

## Rendered again after PR #5 (on YouTube since 2026-12-11)

On 2026-12-11 the film was rendered from commit bcc9ee6, the merge of PR #5, with the
settings of `npm run render` (2 min 45 s), and uploaded as https://youtu.be/2QsVePLtRvc
with the same title, description and settings as the first upload. PR #5 changed what
three scenes show; captions and scene times did not change, and `hyperframes check`
passed on the branch before the merge.

- Results: each scene's sub-line ends with the distance mode's setting, "a fixed lead
  for 5 m/s, early at 3, late at 7" on the drone and "a fixed lead for 2 m/s" on the
  sorter (`planner.v_nom_mps` in `config/spoton.yaml` and `config/sorter.yaml`).
- Trigger modes: the label "camera: one, for all three" sits above the dashed camera box
  instead of across it.
- Drone and faults: a dark patch hides the Rerun viewer's "Software rasterizer" badge
  while the replay clips play (the whole drone scene, the first 20 s of the fault scene).

The file has the same length, format and size as in the table above. Compared with the
2026-12-09 render frame by frame, 1,598 of the 4,176 frames are identical bit for bit,
and frames below 45 dB PSNR are only in the two scenes whose text changed (22.5-37.5 s
and 131.0-151.0 s). The badge patch is small, so the drone and fault frames stay above
45 dB; frames cut out at 70 s and 106 s show the badge gone. The other frames that differ
do so by a few levels per pixel (PSNR at least 48.6 dB): the canvas scenes, as in the
section above, and frames next to the changed scenes. `tools/verify.sh` reports the same
black and frozen stretches as above, and YouTube's copyright check found no issues.

## The replays in 3D (2026-12-12)

The replays are now drawn as 3D scale models from the records of the runs they show
(Three.js 0.160.0; `film/assets/js/field3d.js` and `belt3d.js`), in place of the four
clips of the Rerun screen and the 2D belt. Captions, scene times and every figure on
screen are unchanged.

- Drone (66.5-82 s): the same flight, from its record: the true path, the field, the
  detections, where each valve's spray landed, the true speed with the step marked, and
  the guest terminal as captured, each line at the time it carries.
- Faults (104-124 s): the same three faults, from the faults flight's record. The camera
  holds on the place where the first two faults hit; the panel "In the record" names the
  record's events as they happen (`CTRL_GONE`, the restarted scheduler's first window,
  the end of the edge stream, `RESTART`, the last detection, the guest's `DET_STALE`
  failsafe); weeds that `full` missed keep a yellow ring for 6 s. The terminal keeps a
  fault's lines in a box under its header, which takes the room of the oldest lines.
- Sorter (82-104 s): run S3-stop2-s2 on three belts in 3D, one per mode, with the belt
  speed and its stop marked; the counts and the edge stream are the record's, as before.
- Overview (37.5-48.5 s): both panels in 3D, from the same two records.

Checks: `hyperframes lint` 0 errors, one warning kept (`timeline_track_too_dense` on
`captions.html`). `hyperframes check` 0 errors; the warnings kept are `film_silent`, a
console warning of Three.js (its classic script build is deprecated; the scenes load it
as a plain script), `line_unread` on the permission capture (`#fa-pterm-b`, as above) and
`text_below_floor` (8 groups; the terminal streams are now 14-16 px).

The film was rendered from commit `9441eb6` with the settings of `npm run render`
(2 min 58 s): 174.000 s, 4,176 frames, 1920x1080, 24 fps, H.264 High, yuv420p, BT.709, no
sound, 106.5 MB (4.9 Mbit/s; the detail of the 3D field costs bits). `tools/verify.sh`
reports the same black and frozen stretches as above, none of them in the replays.
Frames looked at: snapshots of every replay scene during the work (among them 38.5, 42.5,
47, 67, 70, 72.5, 78, 81.5, 84, 88, 95, 103, 104.3, 106.4, 110.5, 114.4, 116, 119 and
121.5 s), and from the MP4 the middle of every scene and both sides of every cut.

Known limits of the 3D replays:

- The shapes of the drone, the crops, the weeds, the belt machine and the items are
  illustration, and so is the arc of a blown-off defect; the three valve banks drawn side
  by side are a display convention. The header of each drawing file lists what is data
  and what is not.
- The drone scene still opens as the drone enters the field after its turn, as recorded.

## Narrated (2026-12-12)

Every caption is now spoken, word for word, by ElevenLabs' premade voice River (model
`eleven_v4`, through its text-to-speech API on a paid plan); nobody recorded it, and there
is no music or other sound. `tools/make_voice.py` makes the narration and
`tools/build_captions.py` times the captions to its words; the film's README describes
how (*The narration*). Caption texts and every figure on screen are unchanged. The film
was rendered from the tree committed as `c93b1cb`.

What changed to make room for the voice:

- The film is 177.000 s (2:57), 3 s longer. Scenes whose words did not fit gained time;
  the others gave back what they did not need:

  | scene | before (s) | now (s) |
  |---|---|---|
  | problem | 18.0 | 17.5 |
  | two scenes | 11.0 | 11.5 |
  | architecture | 18.0 | 17.5 |
  | drone | 15.5 | 17.0 |
  | faults | 27.0 | 25.5 |
  | results | 20.0 | 23.5 |
  | why QNX | 16.0 | 16.5 |
  | end card | 7.0 | 6.5 |

  The title (4.5 s), the trigger modes (15 s) and the sorter (22 s) kept their length. The
  drone replay shows 1.5 s more of the same flight (PX4 time 63.7-80.7 s).
- The voice keeps its own pace where its words fit and is up to 14 % faster where they
  did not (ffmpeg's rubberband filter, pitch kept): problem and faults 1.00, sorter 1.01,
  two scenes 1.09, drone 1.11, architecture and results 1.12, trigger modes 1.13, why QNX
  1.14. Pauses over 0.38 s after a full stop, 0.22 s after a comma and 0.25 s between two
  words are shortened, by cutting silence only.
- Each caption is on from 0.12 s before its first word to 0.6 s after its last (1 s for a
  scene's last caption), unless the next one comes sooner, and at least three quarters of
  the reading floor of `hyperframes check`. The last caption (30) is spoken
  right after caption 29, from 161.0 s, before its time in `CAPS` (`voice.json` gives it
  an `at`), and the why-QNX scene's second panel comes with it.
- Pictures that wait for the words that name them: the parts of the architecture (the
  guest, the bridge, the scheduler, the driver, SLM); the results' bars (the drone's at
  "SpotOn hit", the sorter's at "and 99.7") and the targets (at "Drone", "The missed one",
  "Sorter"); the close handler of *Why QNX* ("when the scheduler dies", "the kernel closes
  its file") and its evidence rows in three groups. In the fault scene, which is 1.5 s
  shorter, the permission attempts and the user and group IDs come sooner.

Checks:

- `hyperframes lint`: 0 errors, one warning kept (`timeline_track_too_dense` on
  `captions.html`). `hyperframes check`: 0 errors; its audio checks pass and `film_silent`
  is gone; the other warnings are those kept in the section above (the console warning of
  Three.js, `line_unread` on `#fa-pterm-b`, `text_below_floor` in 8 groups).
- Whisper (large-v3 turbo) over the rendered film's sound, cut at each caption's on and off
  times, hears all 30 captions with no wrong word (numbers and units read either way).
  The sound between captions is digital silence.
- Each scene's narration is -16.1 to -16.2 LUFS with a true peak of at most -2.5 dBTP. The
  film (ffmpeg's `ebur128`): -16.1 LUFS integrated, a loudness range of 1.6 LU, a true peak
  of -5.2 dBFS.
- Each caption's take is the first one made (seed 7). The narration took 2,475 characters
  of the ElevenLabs plan; the takes are cached in `.media/voice/` (ignored by git), so
  placing them again costs nothing.

The film was rendered with the settings of `npm run render` (2 min 50 s): 177.000 s, 4,248
frames, 1920x1080, 24 fps, H.264 High, yuv420p, BT.709; sound AAC-LC, 48 kHz, stereo,
166 kbit/s; 113.4 MB (5.1 Mbit/s). `tools/verify.sh` marks the architecture scene building
up on the dark ground (48.5-50.5 s) as before; the two 0.125 s moments of the silent film
(53.0, 158.5 s) are no longer marked. It finds four still stretches instead of seven: the
title (1.0-4.4 s), the results while the voice reads the drone's missed target
(142.8-146.0 s) and the sorter's targets and the assumptions (149.1-153.8 s), and the end
card (from 171.3 s). The architecture before the driver and the why-QNX diagram are no
longer still: their parts now come with the words. Frames looked at: snapshots during the
work at 21.8, 48.2, 55, 58.6, 61, 64, 82.7, 127.5, 132.8, 137.5, 141, 149.5, 157.6, 159.2,
162, 164.5 and 176.5 s, and from the MP4 the middle of every scene, both sides of every
cut and the 360 px sheet.

Uploaded on 2026-12-12 as https://youtu.be/98Hl1IZbfvo, public, with the title of the
earlier uploads and a description that names the 3D replays and the synthetic narration;
the chapters follow the new scene times. YouTube's copyright check found no issues, and
its watch page gives the length as 2:57. The README's link and the *in the video* times
of its *QNX evidence* table moved to this film (most moments come 1-4 s later than in the
silent film), and so did `docs/devpost.md` and `docs/video/shots.md`.

Known limits of the narration:

- Where its words did not fit, the voice is up to 14 % faster than its own pace and
  pauses are shorter than it made them; the trigger modes, the architecture, the results
  and *Why QNX* sound brisk.
- The voice is synthetic. The film does not say so on screen; the YouTube description,
  this folder's README and `docs/video/script.md` do.
