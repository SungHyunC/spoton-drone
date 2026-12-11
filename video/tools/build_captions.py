"""Write film/compositions/captions.html and the root film/index.html.

Every spoken line of the film is a caption. CAPS gives each caption's text and the time it
comes with its picture. When voice/times.json exists (tools/make_voice.py), a voice speaks
every caption: the captions are timed to its words and held at least read_floor(n) for n
words, and each scene's narration file is placed in index.html as an <audio> clip that plays
at VOICE_LEVEL. Without it the film is silent and each caption is held at least 0.5 s + 0.3 s
per word. Captions never overlap and never cross the end of their scene.
"""
import html
import json
from pathlib import Path

FILM = Path(__file__).resolve().parent.parent / "film"
VOICE = FILM.parent / "voice" / "times.json"
VOICE_LEVEL = -16.0  # LUFS the narration plays at
MONO_IN_STEREO_DB = 3.01  # a mono file played in both channels is heard this much louder (BS.1770)
MAX_VOLUME = 3.98  # data-volume's ceiling (+12 dB)

CAPS = [
    (4.8, 10.3, "A camera sees a target. Further along the track, a valve must act as it passes."),
    (10.4, 15.3, "A timer set when the target is seen is right at one speed only."),
    (15.5, 21.9, "If the track slows after the target is seen, the timer fires too early and misses."),
    (22.3, 27.9, "Three trigger modes run side by side, each on its own valve, with the same detections."),
    (28.0, 32.4, "Red is a timer. Orange is a fixed lead, tuned for one speed."),
    (32.5, 36.8, "Green is SpotOn: every millisecond, it predicts where the spray will land."),
    (37.3, 43.3, "One QNX core, two scenes: a drone spraying weeds, and a sorter blowing defects off a belt."),
    (43.4, 47.8, "The same three QNX programs run both. Only their configuration file differs."),
    (48.8, 53.0, "Vehicle or belt, camera and detector are simulated on the host PC."),
    (53.1, 59.6, "The control runs on QNX 8.0 in a QEMU guest: a bridge, and a scheduler with a 1 ms tick."),
    (59.7, 65.2, "A resource manager presents the valves as files. SLM restarts any of the three that dies."),
    (66.3, 71.1, "A recorded flight, replayed. Right: the valve edges as the QNX guest printed them."),
    (71.3, 76.5, "The drone brakes from 7 to 3 m/s. The green strips stay on the weeds."),
    (76.7, 81.3, "Each line: guest time, bank, nozzle, new state, cause, window, position."),
    (83.3, 86.5, "On the belt, eight air jets blow defects off."),
    (86.6, 89.8, "In this run the belt stops for two seconds."),
    (89.9, 93.8, "As the belt slows and stops, the timer fires too early."),
    (93.9, 96.5, "While the belt stands, no jet fires."),
    (96.6, 100.4, "As it starts again, the timer fires too late."),
    (100.5, 104.9, "SpotOn's jets follow the belt and blow off every defect in this stretch."),
    (105.3, 112.3, "The scheduler is killed while it sprays. The valve driver sees its connection close and shuts every valve at once."),
    (112.6, 119.3, "The valve driver is killed. SLM restarts it, and it closes the valves it finds open in shared memory."),
    (119.6, 124.8, "The detector stops. The scheduler finishes its windows and stays closed."),
    (125.1, 130.4, "Only the scheduler's group may drive a valve. The bridge may only read the edge log."),
    (130.8, 136.4, "On the QNX guest, SpotOn hit 98.9 % of 1,116 weeds and 99.7 % of 728 defects."),
    (136.5, 139.0, "Drone: 6 of 7 targets met."),
    (139.1, 145.6, "The missed one, an edge error of at most 5 cm, is out of reach with our assumed valve jitter."),
    (145.7, 150.3, "Sorter: all 7 met. Everything is simulated; valve and spray models are assumptions."),
    (154.3, 161.4, "A valve cannot outlive its controller: when the scheduler dies, the kernel closes its file and the driver shuts the valves."),
    (161.6, 168.4, "Resource manager, devctl, message passing, pulses, sporadic scheduling, path permissions and SLM: the README names the file and function for each."),
]

SCENES = [
    ("title", 0.0, 4.5),
    ("problem", 4.5, 17.5),
    ("modes", 22.0, 15),
    ("scenes", 37.0, 11.5),
    ("arch", 48.5, 17.5),
    ("drone", 66.0, 17),
    ("sorter", 83.0, 22),
    ("faults", 105.0, 25.5),
    ("results", 130.5, 23.5),
    ("whyqnx", 154.0, 16.5),
    ("endcard", 170.5, 6.5),
]


def read_floor(n):
    """The shortest time a caption of n words may stay up while the voice speaks it: the
    floor of `hyperframes check`, 0.75 x (0.5 s + 0.3 s per word), and 0.05 s."""
    return 0.75 * (0.5 + 0.3 * n) + 0.05


def voice():
    """voice/times.json (tools/make_voice.py), or None for a silent film."""
    return json.loads(VOICE.read_text(encoding="utf-8")) if VOICE.exists() else None


def caption_times(v):
    """Each caption as (on, off, text): timed to the voice when there is one."""
    if v is None:
        return CAPS
    return [(a, b, text) for (a, b), (_, _, text) in zip(v["captions"], CAPS, strict=True)]


def scene_at(t):
    for cid, start, dur in SCENES:
        if start <= t < start + dur:
            return cid, start, dur
    raise AssertionError(f"no scene at {t} s")


def check(caps, v):
    prev = 0.0
    for a, b, text in caps:
        n = len(text.split())
        need = read_floor(n) if v else 0.5 + 0.3 * n
        assert b - a >= need - 1e-6, (text, b - a, need)
        assert a >= prev + 0.05 - 1e-6, (text, a, prev)
        _, start, dur = scene_at(a)
        assert b <= start + dur - 0.1 + 1e-6, (text, b, start + dur)
        prev = b
    for sid, e in (v or {}).get("scenes", {}).items():
        cid, start, dur = scene_at(e["start"])
        assert cid == sid and e["start"] + e["length"] <= start + dur, (sid, e["start"])
    t = 0.0
    for cid, start, dur in SCENES:
        assert abs(start - t) < 1e-9, (cid, start, t)
        t = start + dur
    assert prev <= t
    return t


def audio_clips(v):
    """One <audio> clip per scene's narration, at VOICE_LEVEL."""
    out = ""
    for sid, e in v["scenes"].items():
        vol = min(MAX_VOLUME, round(10 ** ((VOICE_LEVEL - e["lufs"] - MONO_IN_STEREO_DB) / 20), 3))
        out += (
            f'      <audio id="vo-{sid}" class="clip" src="{e["file"]}"'
            f' data-start="{e["start"]:.3f}" data-duration="{e["length"]:.3f}"'
            f' data-volume="{vol}" data-track-index="2"></audio>\n'
        )
    return out


def captions_html(caps):
    divs = "\n".join(
        f'    <div class="cp clip" id="cp-{i:02d}" data-start="{a:g}" data-duration="{round(b - a, 3):g}"'
        f' data-track-index="0"><span>{html.escape(text, quote=False)}</span></div>'
        for i, (a, b, text) in enumerate(caps)
    )
    return f"""<template>
  <style>
    #root {{
      position: absolute;
      inset: 0;
      pointer-events: none;
    }}
    .cp {{
      position: absolute;
      left: 0;
      width: 1920px;
      bottom: 80px;
      text-align: center;
      overflow: visible;
    }}
    .cp span {{
      display: inline-block;
      max-width: 1600px;
      padding: 9px 26px 11px;
      background: rgba(10, 12, 14, 0.8);
      border-radius: 4px;
      color: #f4f6f7;
      font-family: Inter, sans-serif;
      font-size: 40px;
      font-weight: 400;
      line-height: 52px;
      text-wrap: balance;
    }}
  </style>
  <div id="root" data-composition-id="captions" data-width="1920" data-height="1080">
{divs}
  </div>
  <script>
    (function () {{
      // every spoken line of the film, as a caption; the runtime shows each group only in its window
      const tl = gsap.timeline({{ paused: true }});
      document.querySelectorAll("[data-composition-id='captions'] .cp").forEach((g) => {{
        const a = parseFloat(g.dataset.start);
        const b = a + parseFloat(g.dataset.duration);
        const span = g.querySelector("span");
        tl.fromTo(span, {{ opacity: 0 }}, {{ opacity: 1, duration: 0.15, ease: "power2.out" }}, a);
        tl.to(span, {{ opacity: 0, duration: 0.12, ease: "power2.in" }}, b - 0.12);
        tl.set(g, {{ opacity: 0, visibility: "hidden" }}, b);
      }});
      window.__timelines["captions"] = tl;
    }})();
  </script>
</template>
"""


def host(cid, start, dur, lane, kind, z):
    return f"""      <div
        id="{cid}"
        data-composition-id="{cid}"
        data-composition-src="compositions/{cid}.html"
        data-start="{start:g}"
        data-duration="{dur:g}"
        data-track-index="{lane}"
        data-track-kind="{kind}"
        data-width="1920"
        data-height="1080"
        style="z-index: {z}"
      ></div>
"""


def main():
    v = voice()
    caps = caption_times(v)
    total = check(caps, v)
    captions = FILM / "compositions" / "captions.html"
    captions.write_text(captions_html(caps), encoding="utf-8", newline="\n")
    index = FILM / "index.html"
    s = index.read_text(encoding="utf-8")
    a = s.index('    <div id="root"')
    b = s.index("    <script>\n      window.__timelines")
    body = (
        f'    <div id="root" data-composition-id="main" data-start="0" data-duration="{total:g}"'
        ' data-width="1920" data-height="1080">\n'
    )
    for cid, start, dur in SCENES:
        body += host(cid, start, dur, 0, "graphics", 1)
    body += host("captions", 0, total, 1, "captions", 10)
    if v:
        body += audio_clips(v)
    body += "    </div>\n"
    index.write_text(s[:a] + body + s[b:], encoding="utf-8", newline="\n")
    sound = f"voice in {len(v['scenes'])} scenes" if v else "silent"
    print(f"{len(CAPS)} captions, {len(SCENES)} scenes, {total:g} s = {round(total * 24)} frames"
          f" at 24 fps, {sound}")


if __name__ == "__main__":
    main()
