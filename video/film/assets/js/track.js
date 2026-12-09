/* SpotOn explainer: a toy track (one or more lanes) with a camera, one valve per lane, and
 * targets that ride on the track. Not data: a schematic of the problem, drawn so that every
 * frame is a pure function of the scene time t.
 *
 * Geometry: the track moves to the right. A point of the track with track coordinate u is
 * drawn at x = u + p(t), where p is the distance the track has moved since t = 0.
 * Speed: V0 until tSlow, a smooth step down to V1 until tSlowEnd, then V1.
 *
 * A lane's valve "lands" its jet on the track at the valve's x while it is on. When it lands
 * is decided by the lane's mode:
 *   plain, full  the landing is centred on the target (SpotOn predicts it with the current speed)
 *   distance     opens and closes at fixed distances before the target, computed for V0
 *                with the valve lag L: right at V0, early when the track is slower
 *   time         a timer set when the camera sees the target, computed for V0: right at V0,
 *                early when the track slows after the target was seen
 */
(function () {
  const COLOR = { full: "#57D46F", distance: "#F2A33A", time: "#F2645A", plain: "#DDE2E6" };
  const BELT = "#37393B";
  const RAIL = "#8E9498";
  const TARGET = { body: "#36A043", rim: "#23702F", shine: "#86D58F" };
  const ATTN = "#FFD60A";

  function rgba(hex, a) {
    const n = parseInt(hex.slice(1), 16);
    return `rgba(${(n >> 16) & 255},${(n >> 8) & 255},${n & 255},${a})`;
  }

  function mulberry32(a) {
    return function () {
      a |= 0;
      a = (a + 0x6d2b79f5) | 0;
      let t = Math.imul(a ^ (a >>> 15), 1 | a);
      t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
      return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
    };
  }

  window.SpotOnTrack = function (canvas, cfg) {
    const ctx = canvas.getContext("2d");
    const V0 = cfg.V0;
    const V1 = cfg.V1 === undefined ? V0 : cfg.V1;
    const a = cfg.tSlow === undefined ? 1e9 : cfg.tSlow;
    const b = cfg.tSlowEnd === undefined ? a + 1 : cfg.tSlowEnd;
    const L = cfg.lag || 0.2;
    const camX = cfg.camX;
    const valveX = cfg.valveX;
    const x0 = cfg.x0;
    const x1 = cfg.x1;
    const R = cfg.r || 22;
    const HALF = R + 12; // half the length of track a jet should cover around a target

    function speed(t) {
      if (t <= a) return V0;
      if (t >= b) return V1;
      const x = (t - a) / (b - a);
      return V0 + (V1 - V0) * (3 * x * x - 2 * x * x * x);
    }
    function p(t) {
      if (t <= a) return V0 * t;
      if (t <= b) {
        const x = (t - a) / (b - a);
        return V0 * a + (b - a) * (V0 * x + (V1 - V0) * (x * x * x - (x * x * x * x) / 2));
      }
      return V0 * a + ((b - a) * (V0 + V1)) / 2 + V1 * (t - b);
    }
    function pinv(d) {
      let lo = 0;
      let hi = 1;
      while (p(hi) < d) hi *= 2;
      for (let i = 0; i < 60; i++) {
        const mid = (lo + hi) / 2;
        if (p(mid) < d) lo = mid;
        else hi = mid;
      }
      return (lo + hi) / 2;
    }

    // every target: its track coordinate (from the time the camera sees it), and per lane
    // the interval in which that lane's jet lands, with the track it covers
    const lanes = cfg.lanes.map((ln) => {
      const shots = cfg.targets.map((tg) => {
        const mode = tg.mode || ln.mode;
        const u = camX - p(tg.seen);
        let on;
        let off;
        if (mode === "time") {
          on = tg.seen + (valveX - camX - HALF) / V0;
          off = tg.seen + (valveX - camX + HALF) / V0;
        } else if (mode === "distance") {
          on = pinv(valveX - V0 * L - HALF - u) + L;
          off = pinv(valveX - V0 * L + HALF - u) + L;
        } else {
          on = pinv(valveX - HALF - u);
          off = pinv(valveX + HALF - u);
        }
        const uOn = valveX - p(on); // track coordinate under the valve when the jet starts
        const uOff = valveX - p(off);
        const lo = Math.max(uOff, u - R);
        const hi = Math.min(uOn, u + R);
        const cover = Math.max(0, hi - lo) / (2 * R);
        const pass = pinv(valveX + R + 6 - u); // the target is past the valve
        return { mode, u, on, off, uOn, uOff, cover, pass, seen: tg.seen, timer: !!tg.timer };
      });
      return Object.assign({}, ln, { shots });
    });

    // rubber texture, scrolled with the track
    const tileW = 400;
    const tiles = {};
    function tile(h) {
      if (tiles[h]) return tiles[h];
      const c = document.createElement("canvas");
      c.width = tileW;
      c.height = h;
      const tc = c.getContext("2d");
      tc.fillStyle = BELT;
      tc.fillRect(0, 0, tileW, h);
      const rnd = mulberry32(7);
      const dots = Math.round((tileW * h) / 14);
      for (let i = 0; i < dots; i++) {
        const al = rnd() * 0.09;
        tc.fillStyle = rnd() < 0.5 ? `rgba(255,255,255,${al})` : `rgba(0,0,0,${al * 1.5})`;
        tc.fillRect(rnd() * tileW, rnd() * h, 1.5, 1.5);
      }
      for (let k = 0; k < 3; k++) {
        tc.fillStyle = "rgba(255,255,255,0.05)";
        tc.fillRect(rnd() * tileW, 0, 2 + rnd() * 3, h);
      }
      tiles[h] = c;
      return c;
    }

    function disc(x, y, r) {
      ctx.fillStyle = TARGET.rim;
      ctx.beginPath();
      ctx.arc(x, y, r, 0, Math.PI * 2);
      ctx.fill();
      ctx.fillStyle = TARGET.body;
      ctx.beginPath();
      ctx.arc(x, y, r - 3, 0, Math.PI * 2);
      ctx.fill();
      ctx.fillStyle = TARGET.shine;
      ctx.beginPath();
      ctx.arc(x - r * 0.35, y - r * 0.35, r * 0.26, 0, Math.PI * 2);
      ctx.fill();
    }

    function draw(t) {
      ctx.clearRect(0, 0, canvas.width, canvas.height);
      const pt = p(t);
      for (const ln of lanes) {
        const h = ln.h;
        const y0 = ln.y - h / 2;
        ctx.fillStyle = RAIL;
        ctx.fillRect(x0, y0 - 6, x1 - x0, 6);
        ctx.fillRect(x0, y0 + h, x1 - x0, 6);
        ctx.save();
        ctx.beginPath();
        ctx.rect(x0, y0, x1 - x0, h);
        ctx.clip();
        const tl = tile(h);
        const off = ((pt % tileW) + tileW) % tileW;
        for (let xx = x0 + off - tileW; xx < x1; xx += tileW) ctx.drawImage(tl, xx, y0);

        // where the jets landed
        for (const s of ln.shots) {
          if (t < s.on) continue;
          const col = COLOR[s.mode];
          const uHi = s.uOn;
          const uLo = t >= s.off ? s.uOff : valveX - pt;
          const xa = uLo + pt;
          const xb = uHi + pt;
          ctx.fillStyle = rgba(col, 0.32);
          ctx.fillRect(xa, y0 + 8, xb - xa, h - 16);
          ctx.strokeStyle = rgba(col, 0.95);
          ctx.lineWidth = 2;
          ctx.strokeRect(xa + 1, y0 + 9, xb - xa - 2, h - 18);
        }
        // targets, the camera's report, and a ring for a miss
        for (const s of ln.shots) {
          const x = s.u + pt;
          if (x < x0 - 40 || x > x1 + 40) continue;
          disc(x, ln.y, R);
          const age = t - s.seen;
          if (age >= 0 && age < 0.5) {
            ctx.strokeStyle = `rgba(255,255,255,${1 - age / 0.5})`;
            ctx.lineWidth = 3;
            ctx.strokeRect(x - R - 9, ln.y - R - 9, 2 * R + 18, 2 * R + 18);
          }
          if (t >= s.pass && s.cover < 0.5) {
            ctx.strokeStyle = ATTN;
            ctx.lineWidth = 3;
            ctx.setLineDash([7, 6]);
            ctx.beginPath();
            ctx.arc(x, ln.y, R + 9, 0, Math.PI * 2);
            ctx.stroke();
            ctx.setLineDash([]);
          }
        }
        ctx.restore();

        // the valve: a bar across the track with one nozzle, lit while its jet lands
        let open = null;
        for (const s of ln.shots) if (t >= s.on && t < s.off) open = COLOR[s.mode];
        ctx.fillStyle = "#0B0D0F";
        ctx.fillRect(valveX - 5, y0 - 14, 10, h + 28);
        ctx.fillStyle = open || "#4A4F53";
        ctx.strokeStyle = "#0B0D0F";
        ctx.lineWidth = 3;
        ctx.beginPath();
        ctx.arc(valveX, ln.y, open ? 12 : 9, 0, Math.PI * 2);
        ctx.fill();
        ctx.stroke();

        // a timer, counting down from the moment the camera saw the target
        if (ln.timerBar) {
          for (const s of ln.shots) {
            if (!s.timer || t < s.seen || t > s.on + 0.4) continue;
            const full = s.on - s.seen;
            const left = Math.max(0, s.on - t);
            const bw = ln.timerBar.w;
            const bx = ln.timerBar.x;
            const by = ln.timerBar.y;
            ctx.fillStyle = "#262B30";
            ctx.fillRect(bx, by, bw, 12);
            ctx.fillStyle = COLOR.time;
            ctx.fillRect(bx, by, (bw * left) / full, 12);
          }
        }
      }
      if (cfg.camera) {
        const c = cfg.camera;
        ctx.strokeStyle = "rgba(255,255,255,0.8)";
        ctx.lineWidth = 2;
        ctx.setLineDash([10, 8]);
        ctx.strokeRect(camX - c.w / 2, c.top, c.w, c.bottom - c.top);
        ctx.setLineDash([]);
      }
    }

    return { draw, speed, p, lanes };
  };
})();
