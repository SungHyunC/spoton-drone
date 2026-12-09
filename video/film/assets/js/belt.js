/* SpotOn sorter: one recorded run drawn as top views of the belt, one panel per valve bank.
 *
 * The data comes from tools/export_sorter.py (window.SORTER_RUN): the belt's true travel,
 * the items, the detections, and the jets' open intervals as the evaluator lands them (valve
 * lag and jitter of the plant model). draw(t) is a pure function of the run time t (seconds
 * from the start of the stretch), so any frame can be drawn on its own, in any order.
 *
 * Geometry: the ejector bar stays at opt.barX; the belt moves to the right. An item at belt
 * coordinate n is drawn at barX - (n - bar_n(t)) * scale: items ahead of the bar (upstream)
 * are to its left. Across the belt, east is down.
 */
(function () {
  const MODE = { full: "#57D46F", distance: "#F2A33A", time: "#F2645A" };
  const BELT = "#37393B";
  const RAIL = "#8E9498";
  const GOOD = { body: "#D7722E", rim: "#A4561F", shine: "#F2A56C" };
  const DEFECT = { body: "#36A043", rim: "#23702F", shine: "#86D58F" };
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

  function interp(ts, vs) {
    const n = ts.length;
    return function (t) {
      if (t <= ts[0]) return vs[0];
      if (t >= ts[n - 1]) return vs[n - 1];
      let lo = 0;
      let hi = n - 1;
      while (hi - lo > 1) {
        const mid = (lo + hi) >> 1;
        if (ts[mid] <= t) lo = mid;
        else hi = mid;
      }
      const f = (t - ts[lo]) / (ts[hi] - ts[lo]);
      return vs[lo] + f * (vs[hi] - vs[lo]);
    };
  }

  window.SpotOnBelt = function (canvas, data, opt) {
    const ctx = canvas.getContext("2d");
    const W = canvas.width;
    const s = opt.scale;
    const railH = opt.railH || 7;
    const beltE = data.geometry.belt_e;
    const beltH = Math.round((beltE[1] - beltE[0]) * s);
    const barN = interp(data.traj.t, data.traj.bar_n);
    const landN = interp(data.traj.t, data.traj.land_n);
    const speed = interp(data.traj.t, data.traj.v);
    const offsets = data.geometry.offsets;
    const band = data.geometry.band;
    const camAhead = data.geometry.camera_ahead;
    const camFoot = data.geometry.camera_footprint;
    const goods = data.items.filter((i) => i.kind === "good");
    const defects = data.items.filter((i) => i.kind === "defect");
    const ejectDur = opt.ejectDur || 0.16;
    const strips = {};
    for (const m of opt.modes) strips[m] = data.strips.filter((x) => x.mode === m);

    // rubber texture, one metre long, scrolled with the belt (so a stop reads as a stop)
    const tileW = Math.round(s);
    const tile = document.createElement("canvas");
    tile.width = tileW;
    tile.height = beltH;
    {
      const tc = tile.getContext("2d");
      tc.fillStyle = BELT;
      tc.fillRect(0, 0, tileW, beltH);
      const rnd = mulberry32(11);
      const dots = Math.round((tileW * beltH) / 14);
      for (let i = 0; i < dots; i++) {
        const a = rnd() * 0.09;
        tc.fillStyle = rnd() < 0.5 ? `rgba(255,255,255,${a})` : `rgba(0,0,0,${a * 1.5})`;
        tc.fillRect(rnd() * tileW, rnd() * beltH, 1.5, 1.5);
      }
      for (let k = 0; k < 5; k++) {
        tc.fillStyle = "rgba(255,255,255,0.045)";
        tc.fillRect(rnd() * tileW, 0, 2 + rnd() * 4, beltH);
      }
    }

    const pitch = opt.labelH + railH + beltH + railH + opt.gap;
    function beltTop(i) {
      return opt.top + i * pitch + opt.labelH + railH;
    }

    function item(x, y, r, look, alpha, lift) {
      ctx.globalAlpha = alpha;
      ctx.fillStyle = look.rim;
      ctx.beginPath();
      ctx.arc(x, y - lift, r, 0, Math.PI * 2);
      ctx.fill();
      ctx.fillStyle = look.body;
      ctx.beginPath();
      ctx.arc(x, y - lift, Math.max(1, r - 2), 0, Math.PI * 2);
      ctx.fill();
      ctx.fillStyle = look.shine;
      ctx.beginPath();
      ctx.arc(x - r * 0.35, y - lift - r * 0.35, r * 0.28, 0, Math.PI * 2);
      ctx.fill();
      ctx.globalAlpha = 1;
    }

    function tally(m, t) {
      let blown = 0;
      let missed = 0;
      for (const d of defects) {
        if (d.t_pass === null || d.t_pass < 0 || d.t_pass > t) continue;
        if (d.hit[m]) blown++;
        else if (t >= d.t_pass + 0.03) missed++;
      }
      return { blown, missed };
    }

    function draw(t) {
      ctx.clearRect(0, 0, W, canvas.height);
      const bn = barN(t);
      const x = (n) => opt.barX - (n - bn) * s;
      for (let i = 0; i < opt.modes.length; i++) {
        const m = opt.modes[i];
        const y0 = beltTop(i);
        const yc = y0 + beltH / 2;

        ctx.fillStyle = RAIL;
        ctx.fillRect(0, y0 - railH, W, railH);
        ctx.fillRect(0, y0 + beltH, W, railH);
        const off = (((bn * s) % tileW) + tileW) % tileW;
        for (let xx = off - tileW; xx < W; xx += tileW) ctx.drawImage(tile, xx, y0);

        ctx.save();
        ctx.beginPath();
        ctx.rect(0, y0, W, beltH);
        ctx.clip();

        // where this bank's air pulses landed (they grow while a jet is open)
        for (const st of strips[m]) {
          if (st.t_on > t) continue;
          const nb = t >= st.t_off ? st.n_off : landN(t);
          const xa = x(st.n_on);
          const xb = x(nb);
          const left = Math.min(xa, xb);
          const w = Math.max(2, Math.abs(xa - xb));
          if (left > W + 10 || left + w < -10) continue;
          const ya = yc + (st.e - band / 2) * s;
          const h = band * s;
          ctx.fillStyle = rgba(MODE[m], 0.34);
          ctx.fillRect(left, ya + 1, w, h - 2);
          ctx.strokeStyle = rgba(MODE[m], 0.95);
          ctx.lineWidth = 1.5;
          ctx.strokeRect(left + 0.75, ya + 1.75, w - 1.5, h - 3.5);
        }

        for (const g of goods) {
          const gx = x(g.n);
          if (gx < -30 || gx > W + 30) continue;
          item(gx, yc + g.e * s, g.r * s, GOOD, 1, 0);
        }
        for (const d of defects) {
          const dx = x(d.n);
          if (dx < -40 || dx > W + 40) continue;
          const dy = yc + d.e * s;
          const r = d.r * s;
          const tp = d.t_pass;
          if (d.hit[m] && tp !== null && t >= tp) {
            const k = (t - tp) / ejectDur;
            if (k >= 1) continue;
            item(dx, dy, r * (1 + 0.45 * k), DEFECT, 1 - k, 14 * k);
            ctx.strokeStyle = rgba(MODE[m], 1 - k);
            ctx.lineWidth = 3;
            ctx.beginPath();
            ctx.arc(dx, dy, r + 5 + 14 * k, 0, Math.PI * 2);
            ctx.stroke();
            continue;
          }
          item(dx, dy, r, DEFECT, 1, 0);
          if (!d.hit[m] && tp !== null && tp >= 0 && t >= tp + 0.03) {
            ctx.strokeStyle = ATTN;
            ctx.lineWidth = 3;
            ctx.setLineDash([6, 5]);
            ctx.beginPath();
            ctx.arc(dx, dy, r + 7, 0, Math.PI * 2);
            ctx.stroke();
            ctx.setLineDash([]);
          }
        }

        // the camera's view and what it reports (the same detections feed all three banks)
        if (opt.camera !== false) {
          const cx = x(bn + camAhead);
          const cw = camFoot[0] * s;
          ctx.strokeStyle = "rgba(255,255,255,0.75)";
          ctx.lineWidth = 2;
          ctx.setLineDash([9, 7]);
          ctx.strokeRect(cx - cw / 2, y0 + 2, cw, beltH - 4);
          ctx.setLineDash([]);
          for (const det of data.dets) {
            const age = t - det.t;
            if (age < 0 || age > 0.3) continue;
            const r = det.r * s + 6;
            ctx.strokeStyle = `rgba(255,255,255,${1 - age / 0.3})`;
            ctx.lineWidth = 2.5;
            ctx.strokeRect(x(det.n) - r, yc + det.e * s - r, 2 * r, 2 * r);
          }
        }
        ctx.restore();

        // the ejector bar and its eight jets, lit while open
        ctx.fillStyle = "#0B0D0F";
        ctx.fillRect(opt.barX - 4, y0 - railH - 6, 8, beltH + 2 * railH + 12);
        for (let k = 0; k < offsets.length; k++) {
          let open = false;
          for (const st of strips[m]) {
            if (st.nozzle === k && st.t_on <= t && t < st.t_off) {
              open = true;
              break;
            }
          }
          const ny = yc + offsets[k] * s;
          ctx.fillStyle = open ? MODE[m] : "#4A4F53";
          ctx.strokeStyle = "#0B0D0F";
          ctx.lineWidth = 2;
          ctx.beginPath();
          ctx.arc(opt.barX, ny, open ? 8 : 6, 0, Math.PI * 2);
          ctx.fill();
          ctx.stroke();
        }
      }
    }

    return { draw, speed, barN, tally, beltTop, beltH, pitch };
  };
})();
