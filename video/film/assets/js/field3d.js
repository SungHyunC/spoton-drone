/* field3d.js: one recorded drone flight as a 3D scale model, drawn as a function of PX4 time.
 *
 * SpotOnField(host, D, opt) builds the set in the element `host` and returns
 * {draw, pose, project, camera}. D comes from tools/export_drone.py (window.DRONE_RUN,
 * window.FAULTS_RUN). draw(t) draws the flight at PX4 time t in seconds and keeps no state
 * between frames, so any frame can be drawn on its own, in any order.
 *
 * Metres, x = north, y = up, z = east: the PX4 local frame with "down" turned up.
 * From the record: the crops and weeds (where the field's truth file puts them, at their
 * radii), the vehicle's true path and heading, the detections, and each valve's open
 * intervals with where their spray reached the ground (the evaluator's assumed lag, jitter
 * and drift).
 * Display conventions, not data:
 *   - a nozzle's three valve banks, one per trigger mode, are drawn side by side, a third
 *     of the nozzle's band each, as the run's Rerun recording draws them;
 *   - the vehicle leans with its logged acceleration and speed; rotors spin at a fixed rate;
 *   - the shapes of the drone, the crops and the weeds are illustration.
 *
 * opt: {width, height, fov, center: [px, py], cam(t, p) -> {p: [x, y, z], t: [x, y, z], fov},
 *       targets: bool, since: PX4 s or a function of t (strips that began before it, an
 *       earlier lane, are drawn faded), missed: bool (a weed that the evaluator found not
 *       covered by `full` keeps a yellow ring for 6 s after the boom passed it)}
 */
(function () {
  "use strict";
  var MODE = { full: 0x57d46f, distance: 0xf2a33a, time: 0xf2645a };
  var BG = 0x101214;

  function hash(a, b) {
    var v = Math.sin(a * 127.1 + b * 311.7) * 43758.5453;
    return v - Math.floor(v);
  }
  function finder(ts) {
    var n = ts.length;
    return function (t) {
      if (t <= ts[0]) return [0, 0];
      if (t >= ts[n - 1]) return [n - 2, 1];
      var lo = 0, hi = n - 1;
      while (hi - lo > 1) {
        var mid = (lo + hi) >> 1;
        if (ts[mid] <= t) lo = mid;
        else hi = mid;
      }
      return [lo, (t - ts[lo]) / (ts[hi] - ts[lo])];
    };
  }
  function lerp(a, k) {
    return a[k[0]] + (a[k[0] + 1] - a[k[0]]) * k[1];
  }

  /* several geometries in one (non-indexed position + normal), each with its own matrix */
  function merge(T3, parts) {
    var pos = [], nor = [];
    parts.forEach(function (p) {
      var g = p[0].index ? p[0].toNonIndexed() : p[0].clone();
      g.applyMatrix4(p[1]);
      Array.prototype.push.apply(pos, g.attributes.position.array);
      Array.prototype.push.apply(nor, g.attributes.normal.array);
    });
    var out = new T3.BufferGeometry();
    out.setAttribute("position", new T3.Float32BufferAttribute(pos, 3));
    out.setAttribute("normal", new T3.Float32BufferAttribute(nor, 3));
    return out;
  }
  function M(T3, tx, ty, tz, rx, ry, rz, sx, sy, sz) {
    var m = new T3.Matrix4();
    m.compose(new T3.Vector3(tx, ty, tz),
      new T3.Quaternion().setFromEuler(new T3.Euler(rx, ry, rz, "YZX")),
      new T3.Vector3(sx, sy, sz));
    return m;
  }

  /* a crop: a rosette of six narrow leaves; a weed: a clump of broad, rounder leaves (radius 1) */
  function rosette(T3, n, len, wid, lift, tilt) {
    var leaf = new T3.SphereGeometry(1, 10, 6), parts = [];
    for (var k = 0; k < n; k++) {
      parts.push([leaf, M(T3, 0, 0, 0, 0, (k / n) * Math.PI * 2 + 0.3 * k, 0, 1, 1, 1)
        .multiply(M(T3, len * 0.5, lift, 0, 0, 0, tilt, len * 0.5, 0.05 + lift * 0.4, wid))]);
    }
    return merge(T3, parts);
  }

  window.SpotOnField = function (host, D, opt) {
    var T3 = window.THREE;
    var W = opt.width || 1920, H = opt.height || 1080;
    var geo = D.geometry, offsets = geo.offsets, band = geo.band, tau = D.plant.drift_tau_s;
    var modes = D.modes, nb = modes.length;
    var tr = D.traj, at = finder(tr.t);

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
    sc.fog = new T3.Fog(BG, opt.fogNear || 34, opt.fogFar || 95);
    // fov is the vertical field of view of the picture. With opt.center the point the camera
    // aims at lands on that pixel, not the picture's middle: the picture is then a window into a
    // larger frame centred on that point, whose aspect and field of view are set to match.
    var FW = W, FH = H, OX = 0, OY = 0;
    if (opt.center) {
      var dx = Math.round(W / 2 - opt.center[0]), dy = Math.round(H / 2 - opt.center[1]);
      FW = W + 2 * Math.abs(dx); FH = H + 2 * Math.abs(dy);
      OX = dx > 0 ? 2 * dx : 0; OY = dy > 0 ? 2 * dy : 0;
    }
    var camera = new T3.PerspectiveCamera(30, FW / FH, 0.1, 400);
    if (opt.center) camera.setViewOffset(FW, FH, OX, OY, W, H);
    var fovNow = null;
    function setFov(f) {
      if (f === fovNow) return;
      fovNow = f;
      camera.fov = (2 * Math.atan(Math.tan((f * Math.PI) / 360) * (FH / H)) * 180) / Math.PI;
      camera.updateProjectionMatrix();
    }
    setFov(opt.fov || 32);
    var hemi = new T3.HemisphereLight(0xe8eef5, 0x4a3a2c, 1.55);
    sc.add(hemi);
    var sun = new T3.DirectionalLight(0xfff0dc, 2.6);
    sun.castShadow = true;
    sun.shadow.mapSize.set(2048, 2048);
    sun.shadow.bias = -0.0004;
    sun.shadow.normalBias = 0.02;
    var shc = sun.shadow.camera;
    shc.left = -9; shc.right = 9; shc.top = 9; shc.bottom = -9; shc.near = 1; shc.far = 70;
    sc.add(sun);
    sc.add(sun.target);

    function std(c, rough, metal) {
      return new T3.MeshStandardMaterial({ color: c, roughness: rough === undefined ? 0.8 : rough, metalness: metal || 0 });
    }
    function flat(c, op) {
      return new T3.MeshBasicMaterial({ color: c, transparent: op !== undefined, opacity: op === undefined ? 1 : op,
        depthWrite: op === undefined, side: T3.DoubleSide });
    }

    /* ---- the ground: the field's soil (its generated extent), a dark table beyond ---- */
    var table = new T3.Mesh(new T3.PlaneGeometry(1200, 1200), std(0x1a1c1e, 1));
    table.rotation.x = -Math.PI / 2;
    table.position.set(60, -0.02, 0);
    table.receiveShadow = true;
    sc.add(table);
    var b = geo.bounds, n0 = b.n_range_m[0] - 8, n1 = b.n_range_m[1] + 8, e0 = b.e_range_m[0] - 8, e1 = b.e_range_m[1] + 8;
    var Wp = n1 - n0, Hp = e1 - e0, cx = (n0 + n1) / 2, cz = (e0 + e1) / 2;
    // crop rows run north; their east phase, from the crops themselves
    var sx = 0, sy = 0;
    D.crops.forEach(function (c) {
      var a = (c[1] / 0.5) * Math.PI * 2;
      sx += Math.cos(a); sy += Math.sin(a);
    });
    var rowPhase = ((Math.atan2(sy, sx) / (Math.PI * 2)) * 0.5 + 0.5) % 0.5;
    var TILE = 2.0, TPX = 512;
    var tc = document.createElement("canvas");
    tc.width = tc.height = TPX;
    var tx = tc.getContext("2d");
    tx.fillStyle = "#70543e";
    tx.fillRect(0, 0, TPX, TPX);
    for (var i = 0; i < 2600; i++) {   // grain
      var a = hash(i, 1), bb = hash(i, 2), sh = hash(i, 3);
      tx.fillStyle = sh < 0.5 ? "rgba(255,236,210," + (0.03 + 0.05 * hash(i, 4)) + ")" : "rgba(30,18,8," + (0.05 + 0.07 * hash(i, 5)) + ")";
      var rr = 1 + 3 * hash(i, 6);
      tx.fillRect(a * TPX, bb * TPX, rr, rr);
    }
    for (var k = 0; k < TILE / 0.5; k++) {   // a raised band along each crop row, a furrow between
      var eRow = rowPhase + k * 0.5;
      var v = (cz - eRow + Hp / 2) / TILE;
      var y = (1 - (v - Math.floor(v))) * TPX;
      tx.fillStyle = "rgba(255,230,200,0.06)";
      tx.fillRect(0, y - 22, TPX, 44);
      tx.fillStyle = "rgba(25,14,6,0.16)";
      tx.fillRect(0, (y + TPX / 4) % TPX - 6, TPX, 12);
    }
    var soilTex = new T3.CanvasTexture(tc);
    soilTex.wrapS = soilTex.wrapT = T3.RepeatWrapping;
    soilTex.repeat.set(Wp / TILE, Hp / TILE);
    soilTex.anisotropy = R.capabilities.getMaxAnisotropy();
    soilTex.colorSpace = T3.SRGBColorSpace;
    var soil = new T3.Mesh(new T3.PlaneGeometry(Wp, Hp), new T3.MeshStandardMaterial({ map: soilTex, roughness: 1 }));
    soil.rotation.x = -Math.PI / 2;
    soil.position.set(cx, 0, cz);
    soil.receiveShadow = true;
    sc.add(soil);

    /* ---- crops and weeds, at their true places and radii ---- */
    var M4 = new T3.Matrix4(), Q = new T3.Quaternion(), V1 = new T3.Vector3(), V2 = new T3.Vector3(), E = new T3.Euler();
    var C = new T3.Color();
    var cropGeo = rosette(T3, 6, 1.0, 0.17, 0.12, 0.32);
    var crops = new T3.InstancedMesh(cropGeo, std(0xffffff, 0.75), D.crops.length);
    D.crops.forEach(function (c, j) {
      E.set(0, hash(j, 7) * Math.PI * 2, 0);
      M4.compose(V1.set(c[0], 0, c[1]), Q.setFromEuler(E), V2.set(c[2], c[2], c[2]));
      crops.setMatrixAt(j, M4);
      crops.setColorAt(j, C.setHSL(0.33 + 0.02 * hash(j, 8), 0.62, 0.21 + 0.05 * hash(j, 9)));
    });
    crops.castShadow = true;
    crops.receiveShadow = true;
    sc.add(crops);
    var weedGeo = rosette(T3, 7, 0.95, 0.42, 0.2, 0.42);
    var weeds = new T3.InstancedMesh(weedGeo, std(0xffffff, 0.7), D.weeds.length);
    D.weeds.forEach(function (w, j) {
      E.set(0, hash(w.id, 11) * Math.PI * 2, 0);
      M4.compose(V1.set(w.n, 0, w.e), Q.setFromEuler(E), V2.set(w.r, w.r, w.r));
      weeds.setMatrixAt(j, M4);
      weeds.setColorAt(j, C.set(0xa4cd34).offsetHSL(0.01 * (hash(w.id, 12) - 0.5), 0, 0.04 * (hash(w.id, 13) - 0.5)));
    });
    weeds.castShadow = true;
    weeds.receiveShadow = true;
    sc.add(weeds);

    /* ---- the drone (illustration), body frame: x forward, y up, z right ---- */
    var drone = new T3.Group();
    drone.rotation.order = "YZX";
    sc.add(drone);
    function add(geom, mat, x, y, z, parent) {
      var m = new T3.Mesh(geom, mat);
      m.position.set(x, y, z);
      m.castShadow = true;
      (parent || drone).add(m);
      return m;
    }
    var SHELL = std(0xd5dade, 0.45), DARK = std(0x202429, 0.55, 0.2), MID = std(0x5c636a, 0.5, 0.3);
    add(new T3.BoxGeometry(0.66, 0.16, 0.36), SHELL, 0, 0.02, 0);
    add(new T3.BoxGeometry(0.5, 0.06, 0.3), DARK, -0.02, 0.12, 0);
    var tank = add(new T3.CylinderGeometry(0.15, 0.12, 0.26, 20), std(0xeef1f3, 0.35), -0.02, -0.17, 0);
    tank.scale.set(1.25, 1, 1);
    var ARM = new T3.CylinderGeometry(0.022, 0.022, 0.7, 10);
    ARM.rotateZ(Math.PI / 2);
    var rotors = [];
    [[1, 1], [1, -1], [-1, 1], [-1, -1]].forEach(function (q, j) {
      var ang = Math.atan2(q[1], q[0]);
      var arm = add(ARM, MID, 0.25 * Math.cos(ang), 0.04, 0.25 * Math.sin(ang));
      arm.rotation.y = -ang;
      var mx = 0.52 * q[0], mz = 0.52 * q[1];
      add(new T3.CylinderGeometry(0.05, 0.055, 0.09, 14), DARK, mx, 0.08, mz);
      var disc = add(new T3.CircleGeometry(0.34, 40), flat(0x0b0d0f, 0.22), mx, 0.135, mz);
      disc.rotation.x = -Math.PI / 2;
      disc.castShadow = false;
      var hub = new T3.Group();
      hub.position.set(mx, 0.13, mz);
      drone.add(hub);
      add(new T3.BoxGeometry(0.66, 0.008, 0.05), flat(0x15181b, 0.55), 0, 0, 0, hub).castShadow = false;
      rotors.push({ hub: hub, dir: j === 0 || j === 3 ? 1 : -1 });
    });
    [-1, 1].forEach(function (s) {   // skids
      add(new T3.BoxGeometry(0.62, 0.025, 0.025), DARK, 0, -0.37, s * 0.21);
      add(new T3.BoxGeometry(0.025, 0.3, 0.025), DARK, 0.18, -0.22, s * 0.18).rotation.x = s * 0.18;
      add(new T3.BoxGeometry(0.025, 0.3, 0.025), DARK, -0.18, -0.22, s * 0.18).rotation.x = s * 0.18;
    });
    // the boom under the tank with its four nozzles; each holds three valves, one per mode
    var BOOM_Y = -0.44;
    var boomBar = add(new T3.CylinderGeometry(0.018, 0.018, 2.06, 10), MID, geo.x_boom, BOOM_Y, 0);
    boomBar.rotation.x = Math.PI / 2;
    [-0.3, 0.3].forEach(function (z) { add(new T3.BoxGeometry(0.02, 0.2, 0.02), MID, 0, BOOM_Y + 0.1, z); });
    var valveGeo = new T3.CylinderGeometry(0.028, 0.02, 0.08, 12);
    var CLOSED = std(0x3a3f45, 0.5);
    var valves = [];
    function shiftOf(bank) { return (bank - (nb - 1) / 2) * band / 3; }
    for (var bk = 0; bk < nb; bk++) {
      valves.push([]);
      for (var nz = 0; nz < offsets.length; nz++) {
        var vm = add(valveGeo, CLOSED, geo.x_boom, BOOM_Y - 0.04, offsets[nz] + shiftOf(bk));
        vm.userData.open = flat(MODE[modes[bk]]);
        valves[bk].push(vm);
      }
    }
    // the camera pod at the nose, looking ahead and down
    var pod = add(new T3.BoxGeometry(0.1, 0.08, 0.1), DARK, 0.36, -0.06, 0);
    add(new T3.CylinderGeometry(0.03, 0.03, 0.03, 14), flat(0x0a0c0e), 0.41, -0.07, 0).rotation.z = Math.PI / 2.6;
    pod.castShadow = true;

    /* ---- spray: a thin wedge from each open valve to where its spray lands ---- */
    var wedge = new T3.BufferGeometry();
    (function () {
      var A = [0, 0, 0], c1 = [-0.5, -1, -0.5], c2 = [0.5, -1, -0.5], c3 = [0.5, -1, 0.5], c4 = [-0.5, -1, 0.5];
      var tri = [A, c1, c2, A, c2, c3, A, c3, c4, A, c4, c1], arr = [];
      tri.forEach(function (p) { arr.push(p[0], p[1], p[2]); });
      wedge.setAttribute("position", new T3.Float32BufferAttribute(arr, 3));
    })();
    var fans = [];
    for (var b2 = 0; b2 < nb; b2++) {
      fans.push([]);
      for (var n2 = 0; n2 < offsets.length; n2++) {
        var fm = new T3.Mesh(wedge, flat(MODE[modes[b2]], 0.42));
        fm.matrixAutoUpdate = false;
        fm.frustumCulled = false;
        fm.renderOrder = 3;
        sc.add(fm);
        fans[b2].push(fm);
      }
    }

    /* ---- where the spray landed: one strip per open interval ---- */
    var stripGeo = new T3.PlaneGeometry(1, 1);
    stripGeo.rotateX(-Math.PI / 2);
    var stripMat = modes.map(function (m) {
      return new T3.MeshBasicMaterial({ color: MODE[m], transparent: true, opacity: 0.62, depthWrite: false,
        polygonOffset: true, polygonOffsetFactor: -2, polygonOffsetUnits: -2 });
    });
    var SW = (band / 3) * 0.85;
    // strips that began before opt.since (an earlier lane) are drawn faded
    var sinceAt = typeof opt.since === "function" ? opt.since
      : (function (v) { return function () { return v; }; })(opt.since === undefined ? -Infinity : opt.since);
    var stripOld = modes.map(function (m) {
      return new T3.MeshBasicMaterial({ color: MODE[m], transparent: true, opacity: 0.2, depthWrite: false,
        polygonOffset: true, polygonOffsetFactor: -2, polygonOffsetUnits: -2 });
    });
    var strips = D.strips.map(function (s) {
      var m = new T3.Mesh(stripGeo, stripMat[s.bank]);
      m.position.y = 0.004 + 0.001 * s.bank;
      m.renderOrder = 1;
      m.visible = false;
      sc.add(m);
      return { s: s, m: m, k: shiftOf(s.bank) };
    });
    function placeStrip(m, an, ae, bn_, be_) {
      var dn = bn_ - an, de = be_ - ae, len = Math.max(0.03, Math.hypot(dn, de));
      m.position.x = (an + bn_) / 2;
      m.position.z = (ae + be_) / 2;
      m.rotation.y = -Math.atan2(de, dn);
      m.scale.set(len, 1, SW);
    }

    /* ---- detections (a square for 0.3 s); targets: a ring from the detection that announced a
     *      pass of the boom (tools/export_drone.py) until the boom has passed ---- */
    var sq = new T3.RingGeometry(0.82, 1, 4, 1, Math.PI / 4);
    sq.rotateX(-Math.PI / 2);
    var ring = new T3.RingGeometry(0.88, 1, 40);
    ring.rotateX(-Math.PI / 2);
    var detPool = [];
    for (var d0 = 0; d0 < 24; d0++) {
      var dm = new T3.Mesh(sq, flat(0xffffff, 1));
      dm.material.depthTest = false;
      dm.renderOrder = 5;
      dm.visible = false;
      sc.add(dm);
      detPool.push(dm);
    }
    var RING = flat(0xffffff, 0.85), MISSED = flat(0xffd60a, 0.95);
    var targets = D.weeds.map(function (w) {
      var m = new T3.Mesh(ring, RING);
      m.position.set(w.n, 0.012, w.e);
      var r = w.r + 0.07;
      m.scale.set(r, 1, r);
      m.renderOrder = 4;
      m.visible = false;
      sc.add(m);
      return { w: w, m: m };
    });

    /* ---- the camera's view on the ground: a dashed rectangle, and its four rays ---- */
    var foot = new T3.Group();
    sc.add(foot);
    (function () {
      var fa = geo.camera_footprint[0], fc = geo.camera_footprint[1], parts = [], dash = new T3.PlaneGeometry(1, 1);
      dash.rotateX(-Math.PI / 2);
      function edge(x0, z0, x1, z1) {
        var L = Math.hypot(x1 - x0, z1 - z0), nD = Math.floor(L / 0.3);
        for (var q = 0; q < nD; q++) {
          var f0 = (q + 0.1) / nD, f1 = (q + 0.6) / nD;
          var ax = x0 + (x1 - x0) * f0, az = z0 + (z1 - z0) * f0, bx = x0 + (x1 - x0) * f1, bz = z0 + (z1 - z0) * f1;
          var mm = new T3.Matrix4().compose(new T3.Vector3((ax + bx) / 2, 0, (az + bz) / 2),
            new T3.Quaternion().setFromEuler(new T3.Euler(0, -Math.atan2(bz - az, bx - ax), 0)),
            new T3.Vector3(Math.hypot(bx - ax, bz - az), 1, 0.035));
          parts.push([dash, mm]);
        }
      }
      var h0 = geo.camera_ahead - fa / 2, h1 = geo.camera_ahead + fa / 2;
      edge(h0, -fc / 2, h1, -fc / 2); edge(h1, -fc / 2, h1, fc / 2);
      edge(h1, fc / 2, h0, fc / 2); edge(h0, fc / 2, h0, -fc / 2);
      var fm2 = new T3.Mesh(merge(T3, parts), flat(0xffffff, 0.8));
      fm2.position.y = 0.014;
      fm2.renderOrder = 4;
      foot.add(fm2);
    })();
    var rays = new T3.LineSegments(new T3.BufferGeometry(), new T3.LineBasicMaterial({ color: 0xffffff, transparent: true, opacity: 0.28 }));
    rays.geometry.setAttribute("position", new T3.Float32BufferAttribute(new Float32Array(24), 3));
    rays.frustumCulled = false;
    sc.add(rays);

    /* ---- the vehicle's pose at t: path, heading, and a lean that follows the acceleration ---- */
    function pose(t) {
      var k = at(t), h = 0.12;
      var ka = at(t - h), kb = at(t + h);
      var p = { t: t, n: lerp(tr.n, k), e: lerp(tr.e, k), up: lerp(tr.up, k), vn: lerp(tr.vn, k), ve: lerp(tr.ve, k), yaw: lerp(tr.yaw, k) };
      p.v = Math.hypot(p.vn, p.ve);
      p.c = Math.cos(p.yaw); p.s = Math.sin(p.yaw);
      var an = (lerp(tr.vn, kb) - lerp(tr.vn, ka)) / (2 * h), ae = (lerp(tr.ve, kb) - lerp(tr.ve, ka)) / (2 * h);
      var vf = p.c * p.vn + p.s * p.ve;
      p.afwd = p.c * an + p.s * ae;
      p.aright = -p.s * an + p.c * ae;
      p.pitch = -Math.atan((p.afwd + 0.09 * vf) / 9.81);
      p.roll = Math.atan(p.aright / 9.81);
      return p;
    }
    // where spray leaving a valve at t lands (Evaluator.landing), shifted to its bank's third
    function land(p, nozzle, bank) {
      var y = offsets[nozzle] + shiftOf(bank), xb = geo.x_boom;
      return [p.n + p.c * xb - p.s * y + p.vn * tau, p.e + p.s * xb + p.c * y + p.ve * tau];
    }

    var VA = new T3.Vector3(), VB = new T3.Vector3(), VX = new T3.Vector3(), VY = new T3.Vector3(), VZ = new T3.Vector3();
    var P = new T3.Vector3();
    var last = null;

    function draw(t) {
      var p = pose(t);
      drone.position.set(p.n, p.up, p.e);
      drone.rotation.set(p.roll, -p.yaw, p.pitch);
      drone.updateMatrixWorld(true);
      rotors.forEach(function (r, j) { r.hub.rotation.y = r.dir * (t * 2 * Math.PI * 7.3 + j); });

      // valves open now, and their spray
      var open = [], since = sinceAt(t);
      for (var q = 0; q < nb; q++) open.push([false, false, false, false]);
      for (var i2 = 0; i2 < strips.length; i2++) {
        var S = strips[i2], s = S.s;
        if (s.t_on > t) { S.m.visible = false; continue; }
        S.m.material = s.t_on < since ? stripOld[s.bank] : stripMat[s.bank];
        var dn = S.k * s.axis[0], de = S.k * s.axis[1], end;
        if (t >= s.t_off) end = [s.n_off + dn, s.e_off + de];
        else { end = land(p, s.nozzle, s.bank); open[s.bank][s.nozzle] = true; }
        placeStrip(S.m, s.n_on + dn, s.e_on + de, end[0], end[1]);
        S.m.visible = true;
      }
      for (var bk2 = 0; bk2 < nb; bk2++) {
        for (var nz2 = 0; nz2 < offsets.length; nz2++) {
          var vm2 = valves[bk2][nz2], on = open[bk2][nz2], fan = fans[bk2][nz2];
          vm2.material = on ? vm2.userData.open : CLOSED;
          fan.visible = on;
          if (!on) continue;
          VA.set(geo.x_boom, BOOM_Y - 0.07, offsets[nz2] + shiftOf(bk2)).applyMatrix4(drone.matrixWorld);
          var L = land(p, nz2, bk2);
          VB.set(L[0], 0.01, L[1]);
          VX.set(p.c, 0, p.s).multiplyScalar(0.1);
          VZ.set(-p.s, 0, p.c).multiplyScalar(SW);
          VY.copy(VA).sub(VB);
          fan.matrix.makeBasis(VX, VY, VZ).setPosition(VA);
          fan.matrixWorldNeedsUpdate = true;
        }
      }

      // the camera's view on the ground, and the rays from the pod to its corners
      foot.position.set(p.n, 0, p.e);
      foot.rotation.set(0, -p.yaw, 0);
      foot.updateMatrixWorld(true);
      VA.set(0.41, -0.07, 0).applyMatrix4(drone.matrixWorld);
      var ra = rays.geometry.attributes.position.array, fa2 = geo.camera_footprint[0], fc2 = geo.camera_footprint[1];
      [[geo.camera_ahead - fa2 / 2, -fc2 / 2], [geo.camera_ahead + fa2 / 2, -fc2 / 2],
        [geo.camera_ahead + fa2 / 2, fc2 / 2], [geo.camera_ahead - fa2 / 2, fc2 / 2]].forEach(function (cn, j) {
        VB.set(cn[0], 0.014, cn[1]).applyMatrix4(foot.matrixWorld);
        ra.set([VA.x, VA.y, VA.z, VB.x, VB.y, VB.z], j * 6);
      });
      rays.geometry.attributes.position.needsUpdate = true;

      // what the detector reported in the last 0.3 s, and the weeds waiting for the boom
      var used = 0;
      for (var j2 = 0; j2 < D.dets.length && used < detPool.length; j2++) {
        var dt = D.dets[j2], age = t - dt.t;
        if (age < 0 || age > 0.3) continue;
        var dm2 = detPool[used++], rr2 = dt.r + 0.09;
        dm2.position.set(dt.n, 0.02, dt.e);
        dm2.scale.set(rr2 * 1.42, 1, rr2 * 1.42);
        dm2.material.opacity = 1 - age / 0.3;
        dm2.visible = true;
      }
      for (; used < detPool.length; used++) detPool[used].visible = false;
      targets.forEach(function (g) {
        var w = g.w;
        var on2 = false, miss = false;
        for (var q2 = 0; q2 < w.passes.length && !on2; q2++) {
          var ps = w.passes[q2];
          on2 = ps[0] !== null && t >= ps[0] && t < ps[1] + 0.15;
          if (opt.missed && !w.hit.full && t >= ps[1] + 0.15 && t < ps[1] + 6) on2 = miss = true;
        }
        g.m.visible = opt.targets !== false && on2;
        g.m.material = miss ? MISSED : RING;
      });

      var c = opt.cam(t, p);
      camera.position.set(c.p[0], c.p[1], c.p[2]);
      camera.lookAt(c.t[0], c.t[1], c.t[2]);
      setFov(c.fov || opt.fov || 32);
      camera.updateMatrixWorld();
      // the sun high on the far side of the set, a little behind the vehicle: shadows fall towards the camera
      var hx = c.t[0] - c.p[0], hz = c.t[2] - c.p[2], hl = Math.hypot(hx, hz) || 1;
      sun.position.set(c.t[0] + (hx / hl) * 4.5 - p.c * 2, 18, c.t[2] + (hz / hl) * 4.5 - p.s * 2);
      sun.target.position.set(c.t[0], 0, c.t[2]);
      sun.target.updateMatrixWorld();
      R.render(sc, camera);
      last = p;
      return p;
    }

    /* a world point on the screen: {x, y} in px, `on` when in front of the camera and inside */
    function project(x, y, z) {
      P.set(x, y, z).project(camera);
      return { x: (P.x + 1) * W / 2, y: (1 - P.y) * H / 2, on: P.z < 1 && Math.abs(P.x) < 1 && Math.abs(P.y) < 1 };
    }
    return { draw: draw, pose: pose, project: project, camera: camera, canvas: cv, last: function () { return last; } };
  };

  /* a camera that follows the vehicle. Keys [[t, {dist, az, el, up, ahead, side, fov, pin, pn}], ...]:
   * it looks at a point `ahead` metres in front of the vehicle (along the lane), `side` to its
   * right, `up` metres above the ground, from `dist` metres away, `az` degrees round from
   * straight behind towards the vehicle's right and `el` degrees above the ground; eased
   * between keys (quintic). With `pin` (0 to 1) the point slides that far towards the place
   * `pn` (metres north) on the lane, which stays in the picture while the vehicle flies on.
   * The lane's direction is used, not the vehicle's small heading wobble. */
  window.SpotOnField.follow = function (keys) {
    // a key names only what changes: the rest carries over from the key before it
    var base = { ahead: 0, side: 0, up: 1.2, pin: 0 };
    keys = keys.map(function (k) {
      base = Object.assign({}, base, k[1]);
      return [k[0], base];
    });
    function mix(a, b, e) {
      var o = {};
      Object.keys(Object.assign({}, a, b)).forEach(function (q) {
        var av = a[q] === undefined ? b[q] : a[q], bv = b[q] === undefined ? av : b[q];
        o[q] = av + (bv - av) * e;
      });
      return o;
    }
    return function (t, p) {
      var k = keys[0][1];
      if (t >= keys[keys.length - 1][0]) k = keys[keys.length - 1][1];
      else if (t > keys[0][0]) {
        for (var j = 1; j < keys.length; j++) {
          if (t < keys[j][0]) {
            var x = (t - keys[j - 1][0]) / (keys[j][0] - keys[j - 1][0]);
            k = mix(keys[j - 1][1], keys[j][1], x * x * x * (x * (6 * x - 15) + 10));
            break;
          }
        }
      }
      var c = p.c >= 0 ? 1 : -1;                    // +1 northbound, -1 southbound
      var tn = p.n + c * (k.ahead || 0), te = p.e + c * (k.side || 0), ty = k.up === undefined ? 1.2 : k.up;
      if (k.pin > 0) tn += (k.pn - tn) * k.pin;
      var az = (k.az * Math.PI) / 180, el = (k.el * Math.PI) / 180;
      var back = k.dist * Math.cos(el) * Math.cos(az), right = k.dist * Math.cos(el) * Math.sin(az);
      return { p: [tn - c * back, ty + k.dist * Math.sin(el), te + c * right], t: [tn, ty, te], fov: k.fov };
    };
  };
})();
