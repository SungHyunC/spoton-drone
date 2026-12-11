# Review: SpotOn demo film (HyperFrames)

Reviewed 2026-12-09 on the render first published at https://youtu.be/zzO64lg0NW0
(`out/spoton_demo.mp4`; `npm run render` uses the same settings). The video on YouTube
since 2026-12-11, https://youtu.be/2QsVePLtRvc, is a render made after PR #5; what
changed and how it was checked is in the last section.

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
