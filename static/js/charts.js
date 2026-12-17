var colors = {
  ink: "#1f2a37",
  muted: "#6b7785",
  grid: "#e6ebf0",
  accent: "#0f8b8d",
  accent2: "#e0892b",
  band: "rgba(15,139,141,0.12)",
  poor: "rgba(214,69,69,0.14)",
  human: "#7a4fd6"
};

var pad = { l: 40, r: 12, t: 10, b: 22 };

function setCanvas(canvas) {
  var ratio = window.devicePixelRatio || 1;
  var w = canvas.clientWidth || canvas.parentElement.clientWidth;
  var h = canvas.height / (canvas.oldRatio || 1);
  canvas.oldRatio = ratio;
  canvas.width = w * ratio;
  canvas.height = h * ratio;
  canvas.style.height = h + "px";
  var ctx = canvas.getContext("2d");
  ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
  ctx.clearRect(0, 0, w, h);
  ctx.font = "11px system-ui, sans-serif";
  return { ctx: ctx, w: w, h: h };
}

function drawOneLine(ctx, x1, y1, x2, y2) {
  ctx.beginPath();
  ctx.moveTo(x1, y1);
  ctx.lineTo(x2, y2);
  ctx.stroke();
}

function drawGrid(ctx, w, h, xMax, yMin, yMax) {
  ctx.strokeStyle = colors.grid;
  ctx.fillStyle = colors.muted;
  ctx.lineWidth = 1;
  for (var i = 0; i <= 4; i++) {
    var v = yMin + ((yMax - yMin) * i) / 4;
    var y = h - pad.b - ((v - yMin) / (yMax - yMin)) * (h - pad.t - pad.b);
    drawOneLine(ctx, pad.l, y, w - pad.r, y);
    ctx.fillText(Math.abs(v) >= 10 ? v.toFixed(0) : v.toFixed(2), 4, y + 4);
  }
  var steps = Math.min(8, Math.max(1, Math.floor(xMax)));
  for (var j = 0; j <= steps; j++) {
    var t = (xMax * j) / steps;
    var x = pad.l + (t / xMax) * (w - pad.l - pad.r);
    ctx.fillText(t.toFixed(1) + "s", x - 10, h - 6);
  }
}

function showText(ctx, h, message) {
  ctx.fillStyle = colors.muted;
  ctx.font = "13px system-ui, sans-serif";
  ctx.fillText(message, 20, h / 2);
}

function drawLineGraph(canvas, options) {
  var c = setCanvas(canvas);
  var ctx = c.ctx, w = c.w, h = c.h;

  var all = [];
  options.series.forEach(function (s) {
    s.points.forEach(function (p) {
      if (p[1] != null) all.push(p[1]);
    });
  });
  if (options.band) all.push(options.band[0], options.band[1]);
  if (!all.length) {
    showText(ctx, h, options.empty || "No measurable data");
    return;
  }

  var yMin = options.yMin != null ? options.yMin : Math.min.apply(null, all) * 0.9;
  var yMax = options.yMax != null ? options.yMax : Math.max.apply(null, all) * 1.1;
  if (yMax - yMin < 0.000001) {
    yMax += 1;
    yMin -= 1;
  }

  function X(x) {
    return pad.l + (x / options.xMax) * (w - pad.l - pad.r);
  }
  function Y(y) {
    return h - pad.b - ((y - yMin) / (yMax - yMin)) * (h - pad.t - pad.b);
  }

  (options.shade || []).forEach(function (part) {
    ctx.fillStyle = colors.poor;
    ctx.fillRect(X(part[0]), pad.t, X(part[1]) - X(part[0]), h - pad.t - pad.b);
  });
  if (options.band) {
    ctx.fillStyle = colors.band;
    ctx.fillRect(pad.l, Y(options.band[1]), w - pad.l - pad.r, Y(options.band[0]) - Y(options.band[1]));
  }
  drawGrid(ctx, w, h, options.xMax, yMin, yMax);

  options.series.forEach(function (s) {
    ctx.strokeStyle = s.color;
    ctx.lineWidth = s.width || 2;
    ctx.beginPath();
    var started = false;
    s.points.forEach(function (p) {
      if (p[1] == null) {
        started = false;
      } else if (!started) {
        ctx.moveTo(X(p[0]), Y(p[1]));
        started = true;
      } else {
        ctx.lineTo(X(p[0]), Y(p[1]));
      }
    });
    ctx.stroke();
  });

  if (options.playhead != null) {
    ctx.strokeStyle = colors.ink;
    ctx.lineWidth = 1;
    drawOneLine(ctx, X(options.playhead), pad.t, X(options.playhead), h - pad.b);
  }
}

function drawBarGraph(canvas, options) {
  var c = setCanvas(canvas);
  var ctx = c.ctx, w = c.w, h = c.h;
  if (!options.values.length) {
    showText(ctx, h, "Fewer than two drops: no intervals");
    return;
  }
  var yMax = Math.max.apply(null, options.values) * 1.2;

  function X(x) {
    return pad.l + (x / options.xMax) * (w - pad.l - pad.r);
  }
  function Y(y) {
    return h - pad.b - (y / yMax) * (h - pad.t - pad.b);
  }

  drawGrid(ctx, w, h, options.xMax, 0, yMax);
  var median = options.median;
  options.values.forEach(function (v, i) {
    var off = median ? Math.abs(v - median) / median : 0;
    ctx.fillStyle = off > 0.35 ? colors.accent2 : colors.accent;
    ctx.fillRect(X(options.at[i]) - 4, Y(v), 8, h - pad.b - Y(v));
  });
  if (median) {
    ctx.strokeStyle = colors.ink;
    ctx.setLineDash([4, 4]);
    drawOneLine(ctx, pad.l, Y(median), w - pad.r, Y(median));
    ctx.setLineDash([]);
    ctx.fillStyle = colors.ink;
    ctx.fillText("median " + median.toFixed(3) + "s", w - pad.r - 110, Y(median) - 4);
  }
}

function drawDots(canvas, options) {
  var c = setCanvas(canvas);
  var ctx = c.ctx, w = c.w, h = c.h;
  var side = 8;

  function X(t) {
    return side + (t / options.duration) * (w - side * 2);
  }

  var vis = options.visibility || [];
  var barWidth = (w - side * 2) / Math.max(1, vis.length);
  vis.forEach(function (v, i) {
    ctx.fillStyle = v >= 0.6 ? "rgba(58,166,91," + (0.15 + 0.35 * v) + ")" : "rgba(214,69,69,0.45)";
    ctx.fillRect(side + i * barWidth, h - 14, Math.ceil(barWidth), 10);
  });

  ctx.fillStyle = colors.muted;
  ctx.fillText("AI", 0, 20);
  ctx.fillText("you", 0, 70);
  ctx.strokeStyle = colors.grid;
  drawOneLine(ctx, side, 40, w - side, 40);
  drawOneLine(ctx, side, 82, w - side, 82);

  options.events.forEach(function (t, i) {
    var passed = options.playhead != null && t <= options.playhead;
    ctx.fillStyle = passed ? colors.accent : "rgba(15,139,141,0.35)";
    ctx.beginPath();
    ctx.ellipse(X(t), 30, 5, 8, 0, 0, Math.PI * 2);
    ctx.fill();
    if (options.matched && !options.matched.ai.has(i)) {
      ctx.strokeStyle = colors.accent2;
      ctx.lineWidth = 2;
      ctx.stroke();
    }
  });

  (options.taps || []).forEach(function (t, i) {
    ctx.fillStyle = colors.human;
    if (options.matched && !options.matched.human.has(i)) ctx.fillStyle = colors.accent2;
    ctx.fillRect(X(t) - 2, 64, 4, 18);
  });

  if (options.playhead != null) {
    ctx.strokeStyle = colors.ink;
    ctx.lineWidth = 1.5;
    drawOneLine(ctx, X(options.playhead), 4, X(options.playhead), h - 2);
  }
}
