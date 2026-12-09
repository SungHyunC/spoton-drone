# SPEC: SpotOn demo film (QNX Global Hackathon 2026)

GOAL:    a judge understands in under three minutes what SpotOn does, sees it run on the
         QNX 8.0 guest in both scenes (drone, conveyor sorter), sees how it fails safe, and
         leaves with the honest results and where the QNX evidence is in the code.
OUTPUT:  HyperFrames 0.10.25, 1920 x 1080, 24 fps (the drone footage is 24 fps), H.264, no sound.
TIME:    174.0 s x 24 = 4,176 frames. Hard limit of the rules: under 180 s.
SOUND:   none, on purpose: the rules forbid copyrighted music and the first video had none.
         Every spoken line is a caption.

LOOK:    the product's own medium: a graphite engineering console.
         ground #101214 flat; panels #16191C with a 1 px #262B30 edge; ink #ECEFF1,
         secondary #9AA4AB, tertiary #5E6870.
         Only the three trigger modes carry colour, and the same colour everywhere
         (footage, belt panels, bars, terminal): full #57D46F, distance #F2A33A, time #F2645A.
         One attention colour, #FFD60A, only for a missed target or a fault being pointed at.
         Type: Inter 900 for the title (168 px), Inter 700 for scene titles (38-44 px),
         Inter 400 for body and captions (40 px); JetBrains Mono for terminal and code
         (18-26 px; terminal lines are a stream, not meant to be read word by word).
OBJECTS: belt = dark rubber #37393B with metal rails #8E9498; good items orange discs,
         defects green discs (as data/fields/belt_*/ortho.png draws them); ejector bar =
         black bar with 8 round nozzles that light in the bank's colour while open;
         camera view = dashed white rectangle. Drone footage = the first video's Rerun replay
         and guest terminal, cropped, untouched.
MOTION:  arrivals expo.out 0.5 s, exits power2.in 0.2 s, diagram strokes power2.inOut 0.45 s;
         data playback is linear in run time (0.5x for the sorter, said on screen).
         Scene seams: blur swap (0.15 s) between text scenes, hard cut into footage.

SHOTS (film seconds; compositions/<id>.html, captions in tools/build_captions.py):
  s01   0.0-  4.5  title
  s02   4.5- 22.5  problem: one track, a timer right at one speed, early when it slows
  s03  22.5- 37.5  modes: three lanes, same detections, same slowdown; red early, orange
                   a little early, green on target
  s04  37.5- 48.5  scenes: two scenes, one QNX core (drone footage, belt animation)
  s05  48.5- 66.5  arch: architecture, growing part by part
  s06  66.5- 82.0  drone: recorded speed-step flight + captured guest terminal
  s07  82.0-104.0  sorter: run S3-stop2-s2, belt stops 2 s; three banks; edge stream
  s08 104.0-131.0  faults: scheduler killed, valve driver killed, detector stops; permissions
  s09 131.0-151.0  results: bars, targets, assumptions
  s10 151.0-167.0  whyqnx: the close handler; evidence rows + captured thread list
  s11 167.0-174.0  endcard

BANNED:  OS timing figures and any comparison with another OS (hackathon licence rule);
         result numbers (shares, counts, edge errors) that are not in README "Results at a glance";
         reading numbers off the replayed runs as results (S3-stop2-s2 is shown as one run);
         glow, gradients, glass cards, pills, corner brackets, KPI grids, logo in a corner;
         everything fading and sliding up; text that moves while it is read.
QA:      every scene mid-frame; the seams; 360 px phone sheet; ffprobe 174.000 s, 4,176 frames.
