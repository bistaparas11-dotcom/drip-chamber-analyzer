// Tiny canvas chart helpers (no libraries). Exposes window.DripCharts.
(function () {
  "use strict";
  const C = {
    ink: "#1f2a37", muted: "#6b7785", grid: "#e6ebf0", accent: "#0f8b8d", accent2: "#e0892b",
    band: "rgba(15,139,141,0.12)", poor: "rgba(214,69,69,0.14)", human: "#7a4fd6", good: "#3aa65b",
  };

  function setup(canvas) {
    const dpr = window.devicePixelRatio || 1;
    const w = canvas.clientWidth || canvas.parentElement.clientWidth;
    const h = canvas.height / (canvas._dpr || 1);
    canvas._dpr = dpr;
    canvas.width = w * dpr;
    canvas.height = h * dpr;
    canvas.style.height = h + "px";
    const ctx = canvas.getContext("2d");
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, w, h);
    ctx.font = "11px system-ui, sans-serif";
    return { ctx, w, h };
  }

  function axes(ctx, w, h, pad, xMax, yMin, yMax, yTicks, xLabel) {
    ctx.strokeStyle = C.grid; ctx.fillStyle = C.muted; ctx.lineWidth = 1;
    for (let i = 0; i <= yTicks; i++) {
      const v = yMin + ((yMax - yMin) * i) / yTicks;
      const y = h - pad.b - ((v - yMin) / (yMax - yMin)) * (h - pad.t - pad.b);
      ctx.beginPath(); ctx.moveTo(pad.l, y); ctx.lineTo(w - pad.r, y); ctx.stroke();
      ctx.fillText(Math.abs(v) >= 10 ? v.toFixed(0) : v.toFixed(2), 4, y + 4);
    }
    const steps = Math.min(8, Math.max(1, Math.floor(xMax)));
    for (let i = 0; i <= steps; i++) {
      const v = (xMax * i) / steps;
      const x = pad.l + (v / xMax) * (w - pad.l - pad.r);
      ctx.fillText(v.toFixed(1) + "s", x - 10, h - 6);
    }
    if (xLabel) ctx.fillText(xLabel, w - pad.r - 60, h - 6);
  }

  function emptyMsg(ctx, w, h, msg) {
    ctx.fillStyle = C.muted; ctx.font = "13px system-ui, sans-serif";
    ctx.fillText(msg, 20, h / 2);
  }

  /** Line chart. series: [{points:[[x,y|null]], color, width}], band: [lo,hi], playhead: x */
  function line(canvas, opts) {
    const { ctx, w, h } = setup(canvas);
    const pad = { l: 40, r: 12, t: 10, b: 22 };
    const all = opts.series.flatMap((s) => s.points.filter((p) => p[1] != null).map((p) => p[1]));
    if (opts.band) all.push(...opts.band);
    if (!all.length) return emptyMsg(ctx, w, h, opts.empty || "No measurable data");
    let yMin = opts.yMin != null ? opts.yMin : Math.min(...all) * 0.9;
    let yMax = opts.yMax != null ? opts.yMax : Math.max(...all) * 1.1;
    if (yMax - yMin < 1e-6) { yMax += 1; yMin -= 1; }
    const xMax = opts.xMax;
    const X = (x) => pad.l + (x / xMax) * (w - pad.l - pad.r);
    const Y = (y) => h - pad.b - ((y - yMin) / (yMax - yMin)) * (h - pad.t - pad.b);
    (opts.shade || []).forEach(([a, b]) => { ctx.fillStyle = C.poor; ctx.fillRect(X(a), pad.t, X(b) - X(a), h - pad.t - pad.b); });
    if (opts.band) {
      ctx.fillStyle = C.band;
      ctx.fillRect(pad.l, Y(opts.band[1]), w - pad.l - pad.r, Y(opts.band[0]) - Y(opts.band[1]));
    }
    axes(ctx, w, h, pad, xMax, yMin, yMax, 4);
    opts.series.forEach((s) => {
      ctx.strokeStyle = s.color; ctx.lineWidth = s.width || 2; ctx.beginPath();
      let pen = false;
      s.points.forEach(([x, y]) => {
        if (y == null) { pen = false; return; }
        if (!pen) { ctx.moveTo(X(x), Y(y)); pen = true; } else ctx.lineTo(X(x), Y(y));
      });
      ctx.stroke();
    });
    if (opts.playhead != null) {
      ctx.strokeStyle = C.ink; ctx.lineWidth = 1; ctx.beginPath();
      ctx.moveTo(X(opts.playhead), pad.t); ctx.lineTo(X(opts.playhead), h - pad.b); ctx.stroke();
    }
  }

  /** Bar chart of intervals placed at their end time. */
  function bars(canvas, opts) {
    const { ctx, w, h } = setup(canvas);
    const pad = { l: 40, r: 12, t: 10, b: 22 };
    if (!opts.values.length) return emptyMsg(ctx, w, h, "Fewer than two drops: no intervals");
    const yMax = Math.max(...opts.values) * 1.2;
    const X = (x) => pad.l + (x / opts.xMax) * (w - pad.l - pad.r);
    const Y = (y) => h - pad.b - (y / yMax) * (h - pad.t - pad.b);
    axes(ctx, w, h, pad, opts.xMax, 0, yMax, 4);
    const median = opts.median;
    opts.values.forEach((v, i) => {
      const x = X(opts.at[i]);
      const dev = median ? Math.abs(v - median) / median : 0;
      ctx.fillStyle = dev > 0.35 ? C.accent2 : C.accent;
      ctx.fillRect(x - 4, Y(v), 8, h - pad.b - Y(v));
    });
    if (median) {
      ctx.strokeStyle = C.ink; ctx.setLineDash([4, 4]); ctx.beginPath();
      ctx.moveTo(pad.l, Y(median)); ctx.lineTo(w - pad.r, Y(median)); ctx.stroke(); ctx.setLineDash([]);
      ctx.fillStyle = C.ink; ctx.fillText("median " + median.toFixed(3) + "s", w - pad.r - 110, Y(median) - 4);
    }
  }

  /** Rhythm strip: visibility band, AI drops (top row), human taps (bottom row), playhead. */
  function rhythm(canvas, opts) {
    const { ctx, w, h } = setup(canvas);
    const pad = { l: 8, r: 8 };
    const X = (t) => pad.l + (t / opts.duration) * (w - pad.l - pad.r);
    // visibility band
    const vis = opts.visibility || [];
    const bw = (w - pad.l - pad.r) / Math.max(1, vis.length);
    vis.forEach((v, i) => {
      ctx.fillStyle = v >= 0.6 ? "rgba(58,166,91," + (0.15 + 0.35 * v) + ")" : "rgba(214,69,69,0.45)";
      ctx.fillRect(pad.l + i * bw, h - 14, Math.ceil(bw), 10);
    });
    ctx.fillStyle = C.muted;
    ctx.fillText("AI", 0, 20); ctx.fillText("you", 0, 70);
    // AI drops
    ctx.strokeStyle = C.grid; ctx.beginPath(); ctx.moveTo(pad.l, 40); ctx.lineTo(w - pad.r, 40); ctx.moveTo(pad.l, 82); ctx.lineTo(w - pad.r, 82); ctx.stroke();
    opts.events.forEach((t, i) => {
      const lit = opts.playhead != null && t <= opts.playhead;
      ctx.fillStyle = lit ? C.accent : "rgba(15,139,141,0.35)";
      ctx.beginPath(); ctx.ellipse(X(t), 30, 5, 8, 0, 0, Math.PI * 2); ctx.fill();
      if (opts.matched && opts.matched.ai.has(i) === false) { ctx.strokeStyle = C.accent2; ctx.lineWidth = 2; ctx.stroke(); }
    });
    (opts.taps || []).forEach((t, i) => {
      ctx.fillStyle = C.human;
      if (opts.matched && !opts.matched.human.has(i)) ctx.fillStyle = C.accent2;
      ctx.fillRect(X(t) - 2, 64, 4, 18);
    });
    if (opts.playhead != null) {
      ctx.strokeStyle = C.ink; ctx.lineWidth = 1.5; ctx.beginPath();
      ctx.moveTo(X(opts.playhead), 4); ctx.lineTo(X(opts.playhead), h - 2); ctx.stroke();
    }
  }

  window.DripCharts = { line, bars, rhythm, colors: C };
})();
