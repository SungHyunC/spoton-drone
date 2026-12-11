/* belt3d.js: one recorded sorter run as a 3D scale model, drawn as a function of run time.
 *
 * SpotOnBelt3D(host, D, opt) builds the set in the element `host` and returns
 * {draw, tally, speed, project, zOf, half, camY}. D comes from tools/export_sorter.py
 * (window.SORTER_RUN): the belt's true travel, the items, the detections, and each bank's air
 * pulses as the evaluator lands them (the plant's valve lag and jitter). draw(t) draws the
 * run at time t (seconds from the start of the stretch) and keeps no state between frames.
 *
 * Metres. The ejector bar is at x = 0 and the belt runs towards +x; across the belt, z is the
 * belt's e (east towards the viewer). The three banks, one per trigger mode, are drawn on
 * three belts that carry the same items, one bank each, opt.pitch apart: a display
 * convention, as are the shapes of the machine and the items. The items' places and radii,
 * the belt's travel, the detections, the pulses and which defect each bank blew off are the
 * record's.
 *
 * opt: {modes, pitch, width, height, center: [px, py], fov, cam: {p: [x, y, z], t: [x, y, z]}}
 */
(function () {
  "use strict";
  var MODE = { full: 0x57d46f, distance: 0xf2a33a, time: 0xf2645a };
  var BG = 0x101214;
  var EJECT = 0.25;   // s of run time a blown-off defect takes to leave the belt (illustration)

  function interp(ts, vs) {
    var n = ts.length;
    return function (t) {
      if (t <= ts[0]) return vs[0];
      if (t >= ts[n - 1]) return vs[n - 1];
      var lo = 0, hi = n - 1;
      while (hi - lo > 1) {
        var mid = (lo + hi) >> 1;
        if (ts[mid] <= t) lo = mid;
        else hi = mid;
      }
      return vs[lo] + ((t - ts[lo]) / (ts[hi] - ts[lo])) * (vs[hi] - vs[lo]);
    };
  }
  function mulberry32(a) {
    return function () {
      a |= 0;
      a = (a + 0x6d2b79f5) | 0;
      var t = Math.imul(a ^ (a >>> 15), 1 | a);
      t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
      return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
    };
  }

  window.SpotOnBelt3D = function (host, D, opt) {
    var T3 = window.THREE;
    var W = opt.width || 1920, H = opt.height || 1080;
    var geo = D.geometry, offsets = geo.offsets, band = geo.band;
    var HALF = (geo.belt_e[1] - geo.belt_e[0]) / 2;
    var modes = opt.modes, nb = modes.length, PITCH = opt.pitch || 1.1;
    var barN = interp(D.traj.t, D.traj.bar_n), landN = interp(D.traj.t, D.traj.land_n);
    var speed = interp(D.traj.t, D.traj.v);
    function zOf(k) { return (k - (nb - 1) / 2) * PITCH; }
    var goods = D.items.filter(function (i) { return i.kind === "good"; });
    var defects = D.items.filter(function (i) { return i.kind === "defect"; });

    var cv = document.createElement("canvas");
    cv.style.cssText = "position:absolute;left:0;top:0;width:" + W + "px;height:" + H + "px;";
    host.appendChild(cv);
    var R = new T3.WebGLRenderer({ canvas: cv, antialias: true, preserveDrawingBuffer: true });
    R.setPixelRatio(1);
    R.setSize(W, H, false);
    R.shadowMap.enabled = true;
    R.shadowMap.type = T3.PCFSoftShadowMap;
    R.toneMapping = T3.NoToneMapping;
    var sc = new T3.Scene();
    sc.background = new T3.Color(BG);
    sc.fog = new T3.Fog(BG, 14, 30);

    // a window into a larger frame centred on the aim point, as in field3d.js
    var FW = W, FH = H, OX = 0, OY = 0;
    if (opt.center) {
      var dx = Math.round(W / 2 - opt.center[0]), dy = Math.round(H / 2 - opt.center[1]);
      FW = W + 2 * Math.abs(dx); FH = H + 2 * Math.abs(dy);
      OX = dx > 0 ? 2 * dx : 0; OY = dy > 0 ? 2 * dy : 0;
    }
    var camera = new T3.PerspectiveCamera(30, FW / FH, 0.05, 100);
    if (opt.center) camera.setViewOffset(FW, FH, OX, OY, W, H);
    camera.fov = (2 * Math.atan(Math.tan(((opt.fov || 26) * Math.PI) / 360) * (FH / H)) * 180) / Math.PI;
    camera.position.set(opt.cam.p[0], opt.cam.p[1], opt.cam.p[2]);
    camera.lookAt(opt.cam.t[0], opt.cam.t[1], opt.cam.t[2]);
    camera.updateProjectionMatrix();
    camera.updateMatrixWorld();

    sc.add(new T3.HemisphereLight(0xe8eef5, 0x3a3f45, 1.5));
    var sun = new T3.DirectionalLight(0xfff0dc, 2.2);
    sun.position.set(-1.5, 6, -3.5);
    sun.castShadow = true;
    sun.shadow.mapSize.set(2048, 2048);
    sun.shadow.bias = -0.0004;
    sun.shadow.normalBias = 0.01;
    var shc = sun.shadow.camera;
    shc.left = -4; shc.right = 4; shc.top = 4; shc.bottom = -4; shc.near = 1; shc.far = 14;
    sc.add(sun);
    sc.add(sun.target);

    function std(c, rough, metal) {
      return new T3.MeshStandardMaterial({ color: c, roughness: rough === undefined ? 0.8 : rough, metalness: metal || 0 });
    }
    function flat(c, op) {
      return new T3.MeshBasicMaterial({ color: c, transparent: op !== undefined, opacity: op === undefined ? 1 : op,
        depthWrite: op === undefined, side: T3.DoubleSide });
    }
    function box(w, h, d, mat, x, y, z, parent) {
      var m = new T3.Mesh(new T3.BoxGeometry(w, h, d), mat);
      m.position.set(x, y, z);
      m.castShadow = true;
      m.receiveShadow = true;
      (parent || sc).add(m);
      return m;
    }

    /* ---- the floor and the three conveyors (illustration) ---- */
    var FLOOR_Y = -0.78, X0 = -5, X1 = 5;
    var floor = new T3.Mesh(new T3.PlaneGeometry(40, 40), std(0x1b1e21, 1));
    floor.rotation.x = -Math.PI / 2;
    floor.position.y = FLOOR_Y;
    floor.receiveShadow = true;
    sc.add(floor);

    // rubber, one metre long, with a seam every 0.25 m: the texture moves with the belt, so
    // a stop reads as a stop
    var TPX = 512, tc = document.createElement("canvas");
    tc.width = TPX; tc.height = Math.round(TPX * 2 * HALF);
    var tx = tc.getContext("2d"), rnd = mulberry32(11);
    tx.fillStyle = "#37393b";
    tx.fillRect(0, 0, tc.width, tc.height);
    for (var i = 0; i < 9000; i++) {
      var a = rnd() * 0.09;
      tx.fillStyle = rnd() < 0.5 ? "rgba(255,255,255," + a + ")" : "rgba(0,0,0," + a * 1.5 + ")";
      tx.fillRect(rnd() * tc.width, rnd() * tc.height, 2, 2);
    }
    for (var s4 = 0; s4 < 4; s4++) {
      tx.fillStyle = "rgba(0,0,0,0.28)";
      tx.fillRect((s4 / 4) * TPX, 0, 3, tc.height);
      tx.fillStyle = "rgba(255,255,255,0.05)";
      tx.fillRect((s4 / 4) * TPX + 3, 0, 2, tc.height);
    }
    var beltTex = new T3.CanvasTexture(tc);
    beltTex.wrapS = beltTex.wrapT = T3.RepeatWrapping;
    beltTex.repeat.set(X1 - X0, 1);
    beltTex.anisotropy = R.capabilities.getMaxAnisotropy();
    beltTex.colorSpace = T3.SRGBColorSpace;
    var beltMat = new T3.MeshStandardMaterial({ map: beltTex, roughness: 0.9 });
    var FRAME = std(0x8e9498, 0.45, 0.6), DARK = std(0x202429, 0.6, 0.3), LEG = std(0x5c636a, 0.5, 0.4);
    for (var k = 0; k < nb; k++) {
      var z = zOf(k);
      var surf = new T3.Mesh(new T3.PlaneGeometry(X1 - X0, 2 * HALF), beltMat);
      surf.rotation.x = -Math.PI / 2;
      surf.position.set((X0 + X1) / 2, 0, z);
      surf.receiveShadow = true;
      sc.add(surf);
      box(X1 - X0, 0.05, 0.035, FRAME, (X0 + X1) / 2, 0.012, z - HALF - 0.0175);   // side rails
      box(X1 - X0, 0.05, 0.035, FRAME, (X0 + X1) / 2, 0.012, z + HALF + 0.0175);
      box(X1 - X0, 0.12, 2 * HALF, DARK, (X0 + X1) / 2, -0.065, z);                  // the frame under
      for (var lx = -4; lx <= 4; lx += 2) {
        box(0.05, -FLOOR_Y - 0.12, 0.05, LEG, lx, (FLOOR_Y - 0.12) / 2, z - HALF + 0.04);
        box(0.05, -FLOOR_Y - 0.12, 0.05, LEG, lx, (FLOOR_Y - 0.12) / 2, z + HALF - 0.04);
      }
    }

    /* ---- what rides on the belts: one group, moved with the belt's travel ---- */
    var mov = new T3.Group();
    sc.add(mov);
    var M4 = new T3.Matrix4(), Q = new T3.Quaternion(), V1 = new T3.Vector3(), V2 = new T3.Vector3();
    var ball = new T3.SphereGeometry(1, 20, 14);
    var goodMesh = new T3.InstancedMesh(ball, std(0xe5963c, 0.45), goods.length * nb);
    var C = new T3.Color();
    goods.forEach(function (g, j) {
      for (var k2 = 0; k2 < nb; k2++) {
        M4.compose(V1.set(-g.n, g.r * 0.82, zOf(k2) + g.e), Q.identity(), V2.set(g.r, g.r * 0.82, g.r));
        goodMesh.setMatrixAt(j * nb + k2, M4);
        goodMesh.setColorAt(j * nb + k2, C.set(0xe5963c).offsetHSL(0.012 * (((g.id * 37) % 7) / 7 - 0.5), 0, 0.04 * (((g.id * 13) % 5) / 5 - 0.5)));
      }
    });
    goodMesh.castShadow = true;
    goodMesh.receiveShadow = true;
    mov.add(goodMesh);
    var defMesh = new T3.InstancedMesh(ball, std(0x3fae4c, 0.5), defects.length * nb);
    defMesh.castShadow = true;
    mov.add(defMesh);
    defMesh.instanceMatrix.setUsage(T3.DynamicDrawUsage);

    // where each bank's pulses landed, on its own belt
    var stripGeo = new T3.PlaneGeometry(1, 1);
    stripGeo.rotateX(-Math.PI / 2);
    var strips = [];
    D.strips.forEach(function (s) {
      var k3 = modes.indexOf(s.mode);
      if (k3 < 0) return;
      var m = new T3.Mesh(stripGeo, new T3.MeshBasicMaterial({ color: MODE[s.mode], transparent: true, opacity: 0.6,
        depthWrite: false, polygonOffset: true, polygonOffsetFactor: -2, polygonOffsetUnits: -2 }));
      m.position.set(0, 0.002, zOf(k3) + s.e);
      m.renderOrder = 1;
      m.visible = false;
      mov.add(m);
      strips.push({ s: s, m: m, k: k3 });
    });

    // a missed defect keeps a yellow ring once the bar has passed it; where a bank blew one
    // off, a ring of its colour widens and fades
    var ringGeo = new T3.RingGeometry(0.86, 1, 40);
    ringGeo.rotateX(-Math.PI / 2);
    var missRings = [], hitRings = [];
    defects.forEach(function (d) {
      modes.forEach(function (m, k4) {
        if (d.t_pass === null) return;
        if (d.hit[m]) {
          var h = new T3.Mesh(ringGeo, flat(MODE[m], 1));
          h.material.depthTest = false;
          h.renderOrder = 6;
          h.position.set(-d.n, 0.004, zOf(k4) + d.e);
          h.visible = false;
          mov.add(h);
          hitRings.push({ d: d, m: h });
          return;
        }
        var r = new T3.Mesh(ringGeo, flat(0xffd60a, 1));
        r.material.depthTest = false;
        r.renderOrder = 6;
        r.position.set(-d.n, 0.004, zOf(k4) + d.e);
        r.scale.set(d.r + 0.022, 1, d.r + 0.022);
        r.visible = false;
        mov.add(r);
        missRings.push({ d: d, m: r });
      });
    });

    // what the detector reported in the last 0.3 s: the same detections feed every bank
    var sq = new T3.RingGeometry(0.8, 1, 4, 1, Math.PI / 4);
    sq.rotateX(-Math.PI / 2);
    var detPool = [];
    for (var d0 = 0; d0 < 10 * nb; d0++) {
      var dm = new T3.Mesh(sq, flat(0xffffff, 1));
      dm.material.depthTest = false;
      dm.renderOrder = 5;
      dm.visible = false;
      mov.add(dm);
      detPool.push(dm);
    }

    /* ---- the ejector bars with their eight jets, and the air while a jet is open ---- */
    var BAR_Y = 0.15, NOZ_Y = 0.112;
    var nozzles = [], puffs = [];
    var CLOSED = std(0x4a4f53, 0.5, 0.3);
    var nozGeo = new T3.CylinderGeometry(0.014, 0.01, 0.045, 12);
    var wedge = new T3.BufferGeometry();
    (function () {
      var A = [0, 0, 0], c1 = [-0.5, -1, -0.5], c2 = [0.5, -1, -0.5], c3 = [0.5, -1, 0.5], c4 = [-0.5, -1, 0.5];
      var tri = [A, c1, c2, A, c2, c3, A, c3, c4, A, c4, c1], arr = [];
      tri.forEach(function (p) { arr.push(p[0], p[1], p[2]); });
      wedge.setAttribute("position", new T3.Float32BufferAttribute(arr, 3));
    })();
    for (var k5 = 0; k5 < nb; k5++) {
      var zk = zOf(k5);
      box(0.05, 0.045, 2 * HALF + 0.16, DARK, 0, BAR_Y, zk);
      box(0.035, BAR_Y + 0.02, 0.035, DARK, 0, BAR_Y / 2 - 0.01, zk - HALF - 0.07);
      box(0.035, BAR_Y + 0.02, 0.035, DARK, 0, BAR_Y / 2 - 0.01, zk + HALF + 0.07);
      nozzles.push([]);
      puffs.push([]);
      for (var j2 = 0; j2 < offsets.length; j2++) {
        var nm = new T3.Mesh(nozGeo, CLOSED);
        nm.position.set(0, NOZ_Y + 0.0225, zk + offsets[j2]);
        nm.castShadow = true;
        nm.userData.open = flat(MODE[modes[k5]]);
        sc.add(nm);
        nozzles[k5].push(nm);
        var pf = new T3.Mesh(wedge, flat(MODE[modes[k5]], 0.4));
        pf.position.set(0, NOZ_Y, zk + offsets[j2]);
        pf.scale.set(0.035, NOZ_Y, band * 0.9);
        pf.renderOrder = 3;
        pf.visible = false;
        sc.add(pf);
        puffs[k5].push(pf);
      }
    }

    /* ---- the camera: a bridge over each belt with the camera under its middle, its view on
     *      the belt (dashed) and the rays to its corners ---- */
    var CAM_X = -geo.camera_ahead, CAM_Y = 0.32, fa = geo.camera_footprint[0], fc = geo.camera_footprint[1];
    var dash = new T3.PlaneGeometry(1, 1);
    dash.rotateX(-Math.PI / 2);
    var rayPts = [];
    for (var k6 = 0; k6 < nb; k6++) {
      var zc = zOf(k6);
      box(0.03, CAM_Y + 0.02, 0.03, LEG, CAM_X, CAM_Y / 2 - 0.01, zc - HALF - 0.07);
      box(0.03, CAM_Y + 0.02, 0.03, LEG, CAM_X, CAM_Y / 2 - 0.01, zc + HALF + 0.07);
      box(0.035, 0.035, 2 * HALF + 0.17, LEG, CAM_X, CAM_Y, zc);
      box(0.09, 0.07, 0.09, DARK, CAM_X, CAM_Y - 0.05, zc);
      var lens = new T3.Mesh(new T3.CylinderGeometry(0.024, 0.024, 0.02, 16), flat(0x0a0c0e));
      lens.position.set(CAM_X, CAM_Y - 0.092, zc);
      sc.add(lens);
      var fx0 = CAM_X - fa / 2, fx1 = CAM_X + fa / 2, fz0 = zc - Math.min(fc / 2, HALF), fz1 = zc + Math.min(fc / 2, HALF);
      [[fx0, fz0, fx1, fz0], [fx1, fz0, fx1, fz1], [fx1, fz1, fx0, fz1], [fx0, fz1, fx0, fz0]].forEach(function (e) {
        var L = Math.hypot(e[2] - e[0], e[3] - e[1]), nD = Math.max(2, Math.floor(L / 0.06));
        for (var q = 0; q < nD; q++) {
          var f0 = (q + 0.15) / nD, f1 = (q + 0.65) / nD;
          var ax = e[0] + (e[2] - e[0]) * f0, az = e[1] + (e[3] - e[1]) * f0, bx = e[0] + (e[2] - e[0]) * f1, bz = e[1] + (e[3] - e[1]) * f1;
          var dm2 = new T3.Mesh(dash, flat(0xffffff, 0.75));
          dm2.position.set((ax + bx) / 2, 0.004, (az + bz) / 2);
          dm2.rotation.y = -Math.atan2(bz - az, bx - ax);
          dm2.scale.set(Math.hypot(bx - ax, bz - az), 1, 0.008);
          dm2.renderOrder = 4;
          sc.add(dm2);
        }
        rayPts.push(CAM_X, CAM_Y - 0.1, zc, e[0], 0.004, e[1]);
      });
    }
    var rays = new T3.LineSegments(new T3.BufferGeometry(), new T3.LineBasicMaterial({ color: 0xffffff, transparent: true, opacity: 0.3 }));
    rays.geometry.setAttribute("position", new T3.Float32BufferAttribute(rayPts, 3));
    sc.add(rays);

    /* ---- per frame ---- */
    function tally(m, t) {
      var blown = 0, missed = 0;
      defects.forEach(function (d) {
        if (d.t_pass === null || d.t_pass < 0 || d.t_pass > t) return;
        if (d.hit[m]) blown++;
        else if (t >= d.t_pass + 0.03) missed++;
      });
      return { blown: blown, missed: missed };
    }

    function draw(t) {
      var bn = barN(t), ln = landN(t);
      mov.position.x = bn;
      beltTex.offset.x = -bn;

      // the defects: riding, or blown off by a bank that hit them
      defects.forEach(function (d, j) {
        for (var k7 = 0; k7 < nb; k7++) {
          var r = d.r, x = -d.n, y = r * 0.82, zz = zOf(k7) + d.e, sx = r, sy = r * 0.82;
          if (d.hit[modes[k7]] && d.t_pass !== null && t >= d.t_pass) {
            var f = (t - d.t_pass) / EJECT;
            if (f >= 1) { sx = sy = 0; }
            else {   // up and away over the far rail
              y += 0.32 * (1 - (2 * f - 1) * (2 * f - 1)) + 0.1 * f;
              zz -= (HALF + 0.25) * f;
              sx *= 1 - 0.3 * f; sy *= 1 - 0.3 * f;
            }
          }
          M4.compose(V1.set(x, y, zz), Q.identity(), V2.set(sx, sy, sx));
          defMesh.setMatrixAt(j * nb + k7, M4);
        }
      });
      defMesh.instanceMatrix.needsUpdate = true;
      missRings.forEach(function (g) {
        g.m.visible = g.d.t_pass >= 0 && t >= g.d.t_pass + 0.03;
      });
      hitRings.forEach(function (g) {
        var f2 = (t - g.d.t_pass) / (2 * EJECT);
        g.m.visible = f2 >= 0 && f2 < 1;
        if (!g.m.visible) return;
        var rr2 = g.d.r + 0.012 + 0.05 * f2;
        g.m.scale.set(rr2, 1, rr2);
        g.m.material.opacity = 1 - f2;
      });

      // pulses: a strip grows while its jet is open; the jet is lit and blows
      var open = [];
      for (var q = 0; q < nb; q++) open.push(offsets.map(function () { return false; }));
      strips.forEach(function (S) {
        var s = S.s;
        if (s.t_on > t) { S.m.visible = false; return; }
        var nEnd = t >= s.t_off ? s.n_off : ln;
        if (t < s.t_off) open[S.k][s.nozzle] = true;
        var xa = -s.n_on, xb = -nEnd, len = Math.max(0.004, Math.abs(xb - xa));
        S.m.position.x = (xa + xb) / 2;
        S.m.scale.set(len, 1, band * 0.9);
        S.m.visible = true;
      });
      for (var k8 = 0; k8 < nb; k8++) {
        for (var j3 = 0; j3 < offsets.length; j3++) {
          var on = open[k8][j3];
          nozzles[k8][j3].material = on ? nozzles[k8][j3].userData.open : CLOSED;
          puffs[k8][j3].visible = on;
          if (on) puffs[k8][j3].position.x = bn - ln;   // where the air meets the belt
        }
      }

      var used = 0;
      for (var j4 = 0; j4 < D.dets.length && used + nb <= detPool.length; j4++) {
        var dt = D.dets[j4], age = t - dt.t;
        if (age < 0 || age > 0.3) continue;
        for (var k9 = 0; k9 < nb; k9++) {
          var sqm = detPool[used++], rr = dt.r + 0.018;
          sqm.position.set(-dt.n, 0.006, zOf(k9) + dt.e);
          sqm.scale.set(rr * 1.42, 1, rr * 1.42);
          sqm.material.opacity = 1 - age / 0.3;
          sqm.visible = true;
        }
      }
      for (; used < detPool.length; used++) detPool[used].visible = false;

      sun.target.position.set(0, 0, 0);
      sun.target.updateMatrixWorld();
      R.render(sc, camera);
    }

    var P = new T3.Vector3();
    function project(x, y, z) {
      P.set(x, y, z).project(camera);
      return { x: (P.x + 1) * W / 2, y: (1 - P.y) * H / 2 };
    }
    return { draw: draw, tally: tally, speed: speed, project: project, zOf: zOf, half: HALF, camY: CAM_Y };
  };
})();
