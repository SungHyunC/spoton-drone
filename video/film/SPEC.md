# SPEC: SpotOn demo film (QNX Global Hackathon 2026)

GOAL:    a judge understands in under three minutes what SpotOn does, sees it run on the
         QNX 8.0 guest in both scenes (drone, conveyor sorter), sees how it fails safe, and
         leaves with the honest results and where the QNX evidence is in the code.
OUTPUT:  HyperFrames 0.10.25, 1920 x 1080, 24 fps (the drone footage is 24 fps), H.264, no sound.
TIME:    174.0 s x 24 = 4,176 frames. Hard limit of the rules: under 180 s.
SOUND:   none, on purpose: the rules forbid copyrighted music and the first video had none.
         Every spoken line is a caption.

LOOK:    (redesign branch) a field notebook: warm paper, dark ink, serif headings; the
         guest's screens and the recorded footage stay dark, like photos pasted in.
         ground #F2EDE2 flat; panels #E7E0D0 with a 1 px #D6CDB9 edge; ink #1F261D,
         secondary #3B4538, tertiary #5C6658.
         The three trigger modes keep their colours where they fill (footage, belt panels,
         bars, terminal): full #57D46F, distance #F2A33A, time #F2645A; as text on paper they
         are darkened to #23813A, #A8650D and #B83A30. Attention #9A6F00 on paper,
         #FFD60A on the dark panels.
         Type: Playfair Display for the title and scene titles (36 px and up), Lato for body
         and captions (40 px, ink on paper at 92 %); JetBrains Mono for terminal and code.
         BANNED: graphite grounds, blur swaps between scenes.
OBJECTS: belt = dark rubber #37393B with metal rails #8E9498; good items orange discs,
         defects green discs (as data/fields/belt_*/ortho.png draws them); ejector bar =
         black bar with 8 round nozzles that light in the bank's colour while open;
         camera view = dashed white rectangle. Drone footage = the first video's Rerun replay
         and guest terminal, cropped, untouched.
MOTION:  arrivals expo.out 0.5 s, exits power2.in 0.2 s, diagram strokes power2.inOut 0.45 s;
         data playback is linear in run time (0.5x for the sorter, said on screen).
         Scene seams: a wipe from left to right, the way the track moves (in 0.45 s
         power2.inOut, out 0.15 s power3.in), hard cut into footage.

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
