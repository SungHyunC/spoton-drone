"""Write film/compositions/captions.html and the root film/index.html.

Every spoken line of the film is a caption (the film has no sound). Each caption is held
at least 0.5 s + 0.3 s per word, and captions never overlap.
"""
import html
from pathlib import Path

FILM = Path(__file__).resolve().parent.parent / "film"

CAPS = [
    (4.8, 10.3, "A camera sees a target. Further along the track, a valve must act as it passes."),
    (10.4, 15.3, "A timer set when the target is seen is right at one speed only."),
    (15.5, 22.3, "If the track slows after the target is seen, the timer fires too early and misses."),
    (22.8, 28.4, "Three trigger modes run side by side, each on its own valve, with the same detections."),
    (28.5, 32.9, "Red is a timer. Orange is a fixed lead, tuned for one speed."),
    (33.0, 37.3, "Green is SpotOn: every millisecond, it predicts where the spray will land."),
    (37.8, 43.8, "One QNX core, two scenes: a drone spraying weeds, and a sorter blowing defects off a belt."),
    (43.9, 48.3, "The same three QNX programs run both. Only their configuration file differs."),
    (48.8, 53.0, "Vehicle or belt, camera and detector are simulated on the host PC."),
    (53.1, 59.6, "The control runs on QNX 8.0 in a QEMU guest: a bridge, and a scheduler with a 1 ms tick."),
    (59.7, 65.2, "A resource manager presents the valves as files. SLM restarts any of the three that dies."),
    (66.8, 71.6, "A recorded flight, replayed. Right: the valve edges as the QNX guest printed them."),
    (71.8, 77.0, "The drone brakes from 7 to 3 m/s. The green strips stay on the weeds."),
    (77.2, 81.8, "Each line: guest time, bank, nozzle, new state, cause, window, position."),
    (82.3, 85.5, "On the belt, eight air jets blow defects off."),
    (85.6, 88.8, "In this run the belt stops for two seconds."),
    (88.9, 92.8, "As the belt slows and stops, the timer fires too early."),
    (92.9, 95.5, "While the belt stands, no jet fires."),
    (95.6, 99.4, "As it starts again, the timer fires too late."),
    (99.5, 103.9, "SpotOn's jets follow the belt and blow off every defect in this stretch."),
    (104.3, 111.3, "The scheduler is killed while it sprays. The valve driver sees its connection close and shuts every valve at once."),
    (111.6, 118.3, "The valve driver is killed. SLM restarts it, and it closes the valves it finds open in shared memory."),
    (118.6, 123.8, "The detector stops. The scheduler finishes its windows and stays closed."),
    (124.2, 130.8, "Only the scheduler's group may drive a valve. The bridge may only read the edge log."),
    (131.3, 136.9, "On the QNX guest, SpotOn hit 98.9 % of 1,116 weeds and 99.7 % of 728 defects."),
    (137.0, 139.5, "Drone: 6 of 7 targets met."),
    (139.6, 146.1, "The missed one, an edge error of at most 5 cm, is out of reach with our assumed valve jitter."),
    (146.2, 150.8, "Sorter: all 7 met. Everything is simulated; valve and spray models are assumptions."),
    (151.3, 158.4, "A valve cannot outlive its controller: when the scheduler dies, the kernel closes its file and the driver shuts the valves."),
    (158.6, 165.4, "Resource manager, devctl, message passing, pulses, sporadic scheduling, path permissions and SLM: the README names the file and function for each."),
]

SCENES = [
    ("title", 0.0, 4.5),
    ("problem", 4.5, 18),
    ("modes", 22.5, 15),
    ("scenes", 37.5, 11),
    ("arch", 48.5, 18),
    ("drone", 66.5, 15.5),
    ("sorter", 82.0, 22),
    ("faults", 104.0, 27),
    ("results", 131.0, 20),
    ("whyqnx", 151.0, 16),
    ("endcard", 167.0, 7),
]


def check():
    prev = 0.0
    for a, b, text in CAPS:
        need = 0.5 + 0.3 * len(text.split())
        assert b - a >= need - 1e-6, (text, b - a, need)
        assert a >= prev + 0.05, (text, a, prev)
        prev = b
    t = 0.0
    for cid, start, dur in SCENES:
        assert abs(start - t) < 1e-9, (cid, start, t)
        t = start + dur
    assert prev <= t
    return t


def captions_html():
    divs = "\n".join(
        f'    <div class="cp clip" id="cp-{i:02d}" data-start="{a:g}" data-duration="{round(b - a, 3):g}"'
        f' data-track-index="0"><span>{html.escape(text, quote=False)}</span></div>'
        for i, (a, b, text) in enumerate(CAPS)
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
    total = check()
    (FILM / "compositions" / "captions.html").write_text(captions_html(), encoding="utf-8", newline="\n")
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
    body += "    </div>\n"
    index.write_text(s[:a] + body + s[b:], encoding="utf-8", newline="\n")
    print(f"{len(CAPS)} captions, {len(SCENES)} scenes, {total:g} s = {round(total * 24)} frames at 24 fps")


if __name__ == "__main__":
    main()
