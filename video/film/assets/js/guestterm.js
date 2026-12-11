/* guestterm.js: the QNX guest's terminal as captured during a recorded flight, replayed at
 * the times its lines carry (tools/export_drone.py puts them on the PX4 clock).
 *
 * SpotOnTerm(el, D, opt) fills `el` and returns render(t), t in PX4 seconds. The newest
 * opt.rows lines are shown, coloured by valve bank. A line whose cause is not PLAN (and a
 * message of the follower itself, "read: ..." or "--- ...") is marked; with opt.hold > 0
 * the marked lines of the last opt.hold seconds are also kept in a box at the top, one of
 * each kind with its count, as in the first draft of the video: otherwise a fault's lines
 * leave the screen within half a second. The box takes the room of the oldest lines (whole
 * rows of el's line height), so the two never overlap.
 */
(function () {
  "use strict";
  var INK = ["#57D46F", "#F2A33A", "#F2645A"];
  var EDGE = /^\d+\.\d+ bank (\d) nozzle \d (?:ON |OFF) cause (\S+)/;

  function esc(s) {
    return s.replace(/&/g, "&amp;").replace(/</g, "&lt;");
  }
  function style(ln) {
    var m = EDGE.exec(ln);
    if (m) return { ink: INK[+m[1]] || "#C6CCD1", hot: m[2] !== "PLAN" };
    if (ln.indexOf("read:") === 0 || ln.indexOf("--- ") === 0) return { ink: "#FFD60A", hot: true };
    return { ink: "#C6CCD1", hot: false };
  }

  window.SpotOnTerm = function (el, D, opt) {
    var rows = opt.rows || 26, hold = opt.hold || 0;
    var lines = D.term.lines, head = D.term.head;
    var times = lines.map(function (x) { return x[0]; });
    var styled = lines.map(function (x) { return style(x[1]); });
    el.innerHTML = '<div class="gt-held"></div><div class="gt-lines"></div>';
    var heldEl = el.firstChild, linesEl = el.lastChild;
    var lastKey = "", lineH = 0;

    function upto(t) {
      var lo = 0, hi = times.length;
      while (lo < hi) {
        var mid = (lo + hi) >> 1;
        if (times[mid] <= t) lo = mid + 1;
        else hi = mid;
      }
      return lo;
    }
    function render(t) {
      var n = upto(t);
      var a = hold > 0 ? upto(t - hold) : n;
      var key = n + ":" + a;
      if (key === lastKey) return;
      lastKey = key;
      // the marked lines of the last `hold` seconds, one of each kind ("OFF cause RESTART") with its count
      var kinds = {}, order = [];
      for (var j = a; j < n; j++) {
        if (!styled[j].hot) continue;
        var l2 = lines[j][1], m = EDGE.exec(l2);
        var k = m ? l2.split(/\s+/).slice(5, 8).join(" ") : l2;
        if (!kinds[k]) { kinds[k] = [l2, 0]; order.push(k); }
        kinds[k][1]++;
      }
      var room = rows;
      if (order.length) {
        var h = '<div class="gt-held-h">kept here for reading: the lines of the last seconds whose cause is not PLAN</div>';
        order.forEach(function (k) {
          var e = kinds[k];
          h += '<div class="gt-l">' + esc(e[0]) + (e[1] > 1 ? "  x" + e[1] : "") + "</div>";
        });
        heldEl.innerHTML = h;
        heldEl.style.display = "";
        if (!lineH) lineH = parseFloat(getComputedStyle(el).lineHeight) || 20;
        room = Math.max(0, rows - Math.ceil(heldEl.offsetHeight / lineH - 0.01));
      } else {
        heldEl.style.display = "none";
      }
      var html = "", from = Math.max(0, n - room), extra = room - (n - from);
      head.slice(Math.max(0, head.length - extra)).forEach(function (ln) {
        if (extra > 0) html += '<div class="gt-l" style="color:#8C969D">' + (esc(ln) || "&nbsp;") + "</div>";
      });
      for (var i = from; i < n; i++) {
        var s = styled[i], ln = lines[i][1];
        html += '<div class="gt-l' + (s.hot ? " gt-hot" : "") + '" style="color:' + (s.hot ? "#FFD60A" : s.ink) + '">' + (esc(ln) || "&nbsp;") + "</div>";
      }
      linesEl.innerHTML = html;
    }
    return render;
  };
})();
