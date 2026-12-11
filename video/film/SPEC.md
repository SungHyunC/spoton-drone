# SPEC: SpotOn demo film (QNX Global Hackathon 2026)

GOAL:    a judge understands in under three minutes what SpotOn does, sees it run on the
         QNX 8.0 guest in both scenes (drone, conveyor sorter), sees how it fails safe, and
         leaves with the honest results and where the QNX evidence is in the code.
OUTPUT:  HyperFrames 0.10.25, 1920 x 1080, 24 fps, H.264, with the narration (AAC).
TIME:    177.0 s x 24 = 4,248 frames. Hard limit of the rules: under 180 s.
SOUND:   the narration only: a synthetic voice (ElevenLabs, the premade voice River) says
         every caption word for word, at -16 LUFS (voice/voice.json, tools/make_voice.py).
         No music and no effects: the rules forbid copyrighted music. Captions are timed to
         the words; a few pictures wait for the word that names them.

LOOK:    the product's own medium: a graphite engineering console.
         ground #101214 flat; panels #16191C with a 1 px #262B30 edge; ink #ECEFF1,
         secondary #9AA4AB, tertiary #5E6870.
         Only the three trigger modes carry colour, and the same colour everywhere
         (3D replays, bars, terminal): full #57D46F, distance #F2A33A, time #F2645A.
         One attention colour, #FFD60A, only for a missed target or a fault being pointed at.
         Type: Inter 900 for the title (168 px), Inter 700 for scene titles (38-44 px),
         Inter 400 for body and captions (40 px); JetBrains Mono for terminal and code
         (18-26 px; terminal lines are a stream, not meant to be read word by word).
OBJECTS: the replays are 3D scale models of the records (assets/js/field3d.js, belt3d.js;
         Three.js 0.160.0), lit by a high sun with soft shadows, on the graphite ground.
         Field: brown soil, rows of crops, yellow-green weeds at their recorded places and
         radii. Drone: white body, dark rotors, a boom of 4 nozzles whose valves light in the
         bank's colour while open. Spray strips where the evaluator lands each valve's
         spray, the three banks side by side (an earlier lane's strips faded). Detection =
         white square; weed waiting for the boom = white ring; weed that full missed =
         yellow ring; camera view = dashed white rectangle with faint rays.
         Belt: dark rubber with metal rails; good items orange, defects green (as
         data/fields/belt_*/ortho.png draws them); ejector bar with 8 nozzles that light in
         the bank's colour while open; a blown-off defect lifts off the belt; one camera
         bridge per belt with its dashed view.
         Terminal = the guest's output as captured, each line at the time it carries.
MOTION:  arrivals expo.out 0.5 s, exits power2.in 0.2 s, diagram strokes power2.inOut 0.45 s;
         data playback is linear in run time (0.5x for the sorter, said on screen).
         Replay cameras move slowly, set by hand per scene: following the drone, then held
         on the place of a fault; the sorter's camera stands still.
         Scene seams: blur swap (0.15 s) between text scenes, hard cut into the replays.

SHOTS (film seconds; compositions/<id>.html, captions in tools/build_captions.py):
  s01   0.0-  4.5  title
  s02   4.5- 22.0  problem: one track, a timer right at one speed, early when it slows
  s03  22.0- 37.0  modes: three lanes, same detections, same slowdown; red early, orange
                   a little early, green on target
  s04  37.0- 48.5  scenes: two scenes, one QNX core (drone flight and belt, both 3D replays)
  s05  48.5- 66.0  arch: architecture, growing part by part as the voice names the parts
  s06  66.0- 83.0  drone: recorded speed-step flight + captured guest terminal
  s07  83.0-105.0  sorter: run S3-stop2-s2, belt stops 2 s; three banks; edge stream
  s08 105.0-130.5  faults: scheduler killed, valve driver killed, detector stops; permissions
  s09 130.5-154.0  results: bars, targets, assumptions
  s10 154.0-170.5  whyqnx: the close handler; evidence rows + captured thread list
  s11 170.5-177.0  endcard

BANNED:  OS timing figures and any comparison with another OS (hackathon licence rule);
         result numbers (shares, counts, edge errors) that are not in README "Results at a glance";
         reading numbers off the replayed runs as results (S3-stop2-s2 is shown as one run);
         glow, gradients, glass cards, pills, corner brackets, KPI grids, logo in a corner;
         everything fading and sliding up; text that moves while it is read.
QA:      every scene mid-frame; the seams; 360 px phone sheet; ffprobe 177.000 s, 4,248 frames;
         the narration's loudness (-16 LUFS) and Whisper over the rendered sound.
