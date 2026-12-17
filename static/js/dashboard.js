var sessionId = document.getElementById("app").dataset.session;

var data = null;
var drops = [];
var visibility = [];
var fps = 30;
var duration = 1;
var medianGap = null;
var nextDrop = 0;
var lastTime = 0;
var taps = [];
var tapping = false;
var lastProgress = -1;
var lastProgressTime = Date.now();
var audio = null;
var soundBefore = true;
var lastChartTime = 0;

function $(selector) {
  return document.querySelector(selector);
}

function getToken() {
  return $("[name=csrfmiddlewaretoken]").value;
}

function fixNumber(value, digits) {
  if (value == null || Number.isNaN(value)) return "–";
  return Number(value).toFixed(digits || 0);
}

function getUrl(path) {
  return "/api/sessions/" + sessionId + "/" + path;
}

async function checkStatus() {
  var response = await fetch(getUrl("progress/"));
  var p = await response.json();

  $("#status-pill").textContent = p.status;
  $("#status-pill").className = "pill pill-" + p.status;
  if (p.status === "completed") {
    getData();
    return;
  }

  $("#processing").hidden = false;
  var percent = Math.round((p.progress || 0) * 100);
  $("#processing .bar").style.width = percent + "%";
  $("#processing .progress-label").textContent = percent + "% · " + (p.stage || "queued");

  var button = $("#reprocess-btn");
  if (p.status === "failed") {
    $("#failed-msg").hidden = false;
    $("#failed-msg").textContent = "Processing failed: " + (p.error || "unknown error");
    button.hidden = false;
    return;
  }
  if (p.status === "uploaded") {
    button.hidden = false;
    button.textContent = "Start analysis";
  }
  if (p.progress !== lastProgress) {
    lastProgress = p.progress;
    lastProgressTime = Date.now();
  } else if (Date.now() - lastProgressTime > 60000) {
    button.hidden = false;
    button.textContent = "Progress stalled: restart analysis";
  }
  setTimeout(checkStatus, 1000);
}

async function tryAgain() {
  $("#failed-msg").hidden = true;
  $("#reprocess-btn").hidden = true;
  await fetch(getUrl("process/"), { method: "POST", headers: { "X-CSRFToken": getToken() } });
  checkStatus();
}

async function getData() {
  var response = await fetch(getUrl("results/"));
  data = await response.json();
  var s = data.summary;
  drops = (s.events || []).map(function (e) { return e.timestamp_seconds; });
  visibility = s.per_frame_visibility || [];
  fps = s.video.fps;
  duration = data.session.video.duration_s || s.video.duration_s;
  medianGap = s.rate.median_interval_s;
  taps = data.session.human.tap_times || [];

  $("#processing").hidden = true;
  $("#results").hidden = false;
  showResult(s.flow);
  showNumbers(s);
  showAlerts();
  showCompare();
  drawCharts(null);
  setVideo();

  $("#dl-events").href = getUrl("csv/events/");
  $("#dl-meas").href = getUrl("csv/measurements/");
  $("#dl-alerts").href = getUrl("csv/alerts/");
  $("#dl-report").href = "/sessions/" + sessionId + "/report/";
}

function showResult(flow) {
  var box = $("#observation");
  box.className = "observation-banner obs-" + flow.observation;
  box.querySelector(".obs-label").textContent = flow.label;
  var text = "";
  if (flow.bounds) {
    text = "Configured range " + flow.bounds[0] + "–" + flow.bounds[1] + " drops/min.";
  }
  if (flow.observation === "insufficient_visibility") {
    text = "The chamber was clearly visible in only " + (flow.visible_fraction * 100).toFixed(0) +
      "% of frames, so the AI gives no measurement rather than a guess.";
  }
  box.querySelector(".obs-sub").textContent = text;
}

function showNumbers(s) {
  var hidden = s.flow.observation === "insufficient_visibility";

  $("#s-total").textContent = hidden ? "?" : s.rate.total_drops;
  $("#s-rate").textContent = hidden ? "?" : fixNumber(s.flow.rate_dpm);
  if (hidden) {
    $("#s-rate-sub").textContent = "abstained: low visibility";
  } else {
    $("#s-rate-sub").textContent = "drops/min (median interval) · count/time " + fixNumber(s.rate.count_rate_dpm);
  }

  var ml = s.infusion.estimated_ml_per_hour;
  $("#s-ml").textContent = ml == null ? "–" : fixNumber(ml);
  if (s.infusion.drop_factor) {
    $("#s-ml-sub").textContent = "mL/hour at " + s.infusion.drop_factor + " drops/mL";
  } else {
    $("#s-ml-sub").textContent = "mL/hour: enter a drop factor to estimate";
  }

  $("#s-interval").textContent = hidden ? "?" : fixNumber(s.rate.mean_interval_s, 3);
  if (s.rate.interval_cv != null) {
    $("#s-interval-sub").textContent = "seconds (mean) · variation " + (s.rate.interval_cv * 100).toFixed(0) + "%";
  } else {
    $("#s-interval-sub").textContent = "seconds (mean)";
  }

  $("#s-liquid").textContent = s.liquid.measurable ? (s.liquid.median * 100).toFixed(0) + "%" : "not measurable";
  $("#s-vis").textContent = (s.visibility.visible_fraction * 100).toFixed(0) + "%";
  $("#s-vis-sub").textContent = "frames with chamber clearly seen · mean conf " + fixNumber(s.visibility.mean_score, 2);
}

function makeButton(text, onClick) {
  var button = document.createElement("button");
  button.className = "btn btn-ghost btn-sm";
  button.textContent = text;
  button.onclick = onClick;
  return button;
}

async function showAlerts() {
  var response = await fetch(getUrl("alerts/"));
  var alerts = (await response.json()).alerts;
  var list = $("#alerts");
  list.innerHTML = "";
  if (!alerts.length) {
    list.innerHTML = '<li class="muted">No alerts raised for this clip.</li>';
    return;
  }

  alerts.forEach(function (a) {
    var item = document.createElement("li");
    item.className = "alert alert-" + a.alert_type + (a.acknowledged ? " ack" : "");
    item.innerHTML = "<div><strong>" + a.alert_type.replace(/_/g, " ") + "</strong> " +
      '<span class="muted">' + a.start_s.toFixed(1) + "–" + a.end_s.toFixed(1) + " s</span></div><p></p>";
    item.querySelector("p").textContent = a.message;

    var row = item.querySelector("div");
    row.appendChild(makeButton("Show", function () {
      $("#video").currentTime = a.start_s;
      syncVideo();
    }));
    if (!a.acknowledged) {
      row.appendChild(makeButton("Acknowledge", async function () {
        await fetch(getUrl("alerts/" + a.id + "/ack/"), { method: "POST", headers: { "X-CSRFToken": getToken() } });
        showAlerts();
      }));
    }
    list.appendChild(item);
  });
}

function getBadParts() {
  var parts = [];
  var start = null;
  visibility.concat([1]).forEach(function (v, i) {
    if (v < 0.6 && start == null) start = i;
    if (v >= 0.6 && start != null) {
      parts.push([start / fps, i / fps]);
      start = null;
    }
  });
  return parts;
}

function drawCharts(playhead) {
  var s = data.summary;
  var m = data.measurements;
  var shade = getBadParts();

  drawLineGraph($("#chart-rate"), {
    xMax: duration,
    playhead: playhead,
    band: s.flow.bounds,
    shade: shade,
    series: [{ points: m.map(function (p) { return [p.timestamp_seconds, p.drops_per_minute]; }), color: colors.accent }],
    empty: "No trustworthy rate: too few drops or low visibility"
  });

  drawBarGraph($("#chart-intervals"), {
    values: s.rate.intervals_s || [],
    at: drops.slice(1),
    xMax: duration,
    median: medianGap
  });

  drawLineGraph($("#chart-liquid"), {
    xMax: duration,
    playhead: playhead,
    yMin: 0,
    yMax: 1,
    shade: shade,
    series: [
      { points: m.map(function (p) { return [p.timestamp_seconds, p.relative_liquid_height]; }), color: colors.accent2 },
      { points: m.map(function (p) { return [p.timestamp_seconds, p.visibility_score]; }), color: "rgba(58,166,91,0.7)", width: 1 }
    ]
  });

  drawRhythm(playhead);
}

function drawRhythm(playhead) {
  drawDots($("#rhythm"), {
    duration: duration,
    events: drops,
    taps: taps,
    visibility: visibility,
    playhead: playhead,
    matched: compareTaps()
  });
}

function startSound() {
  if (!audio) {
    audio = new (window.AudioContext || window.webkitAudioContext)();
  }
  if (audio.state === "suspended") audio.resume();
}

function playSound(gap) {
  if (!$("#sound-toggle").checked || !audio) return;
  var notes = 0;
  if (gap && medianGap) {
    notes = Math.max(-12, Math.min(12, -12 * Math.log2(gap / medianGap)));
  }
  var pitch = 880 * Math.pow(2, notes / 12);
  var now = audio.currentTime;
  var tone = audio.createOscillator();
  var volume = audio.createGain();
  tone.type = "sine";
  tone.frequency.setValueAtTime(pitch * 1.5, now);
  tone.frequency.exponentialRampToValueAtTime(pitch, now + 0.03);
  volume.gain.setValueAtTime(0.0001, now);
  volume.gain.exponentialRampToValueAtTime(0.35, now + 0.005);
  volume.gain.exponentialRampToValueAtTime(0.0001, now + 0.35);
  tone.connect(volume).connect(audio.destination);
  tone.start(now);
  tone.stop(now + 0.4);
}

function blinkDot() {
  var dot = $("#pulse");
  dot.classList.remove("on");
  void dot.offsetWidth;
  dot.classList.add("on");
}

function setVideo() {
  var video = $("#video");
  video.src = data.session.video.annotated_url || data.session.video.original_url;

  $("#source-select").onchange = function (e) {
    var time = video.currentTime;
    if (e.target.value === "annotated") {
      video.src = data.session.video.annotated_url;
    } else {
      video.src = data.session.video.original_url;
    }
    video.currentTime = time;
  };

  $("#play-btn").onclick = function () {
    startSound();
    if (video.paused) {
      video.play();
    } else {
      video.pause();
    }
  };
  video.onplay = function () { $("#play-btn").textContent = "Pause"; };
  video.onpause = function () { $("#play-btn").textContent = "Play"; };
  video.onseeked = syncVideo;
  video.onended = function () {
    if (tapping) stopCount();
  };
  $("#speed").onchange = function (e) {
    video.playbackRate = parseFloat(e.target.value);
  };
  requestAnimationFrame(keepChecking);
}

function syncVideo() {
  var time = $("#video").currentTime;
  nextDrop = drops.findIndex(function (d) { return d > time; });
  if (nextDrop < 0) nextDrop = drops.length;
  lastTime = time;
  updateCount(time);
}

function updateCount(time) {
  var count = drops.filter(function (d) { return d <= time; }).length;
  $("#s-live").textContent = "live: " + count + " at " + time.toFixed(2) + " s";
  var frame = Math.min(visibility.length - 1, Math.floor(time * fps));
  $("#fog").hidden = !(frame >= 0 && visibility[frame] < 0.6);
  drawRhythm(time);
}

function keepChecking(now) {
  var video = $("#video");
  var time = video.currentTime;
  if (time < lastTime - 0.05) syncVideo();
  while (nextDrop < drops.length && drops[nextDrop] <= time) {
    if (!tapping) {
      playSound(nextDrop > 0 ? drops[nextDrop] - drops[nextDrop - 1] : null);
      blinkDot();
    }
    nextDrop++;
  }
  lastTime = time;
  if (!video.paused) {
    updateCount(time);
    if (now - lastChartTime > 250) {
      drawCharts(time);
      lastChartTime = now;
    }
  }
  requestAnimationFrame(keepChecking);
}

function changeButtons(active) {
  $("#tap-btn").disabled = !active;
  $("#tap-start").hidden = active;
  $("#tap-cancel").hidden = !active;
}

function startCount() {
  var video = $("#video");
  startSound();
  soundBefore = $("#sound-toggle").checked;
  taps = [];
  tapping = true;
  $("#tap-count").textContent = "0";
  changeButtons(true);
  $("#sound-toggle").checked = false;
  video.playbackRate = parseFloat($("#tap-speed").value);
  video.currentTime = 0;
  video.loop = false;
  syncVideo();
  video.play();
  $("#tap-btn").focus();
}

function addTap() {
  if (!tapping) return;
  taps.push(+$("#video").currentTime.toFixed(3));
  $("#tap-count").textContent = taps.length;
  drawRhythm($("#video").currentTime);
}

async function stopCount() {
  tapping = false;
  changeButtons(false);
  $("#tap-start").textContent = "Count again";
  $("#sound-toggle").checked = soundBefore;
  var video = $("#video");
  var response = await fetch(getUrl("human-count/"), {
    method: "POST",
    headers: { "X-CSRFToken": getToken(), "Content-Type": "application/json" },
    body: JSON.stringify({ tap_times: taps, playback_rate: video.playbackRate })
  });
  data.session.human = await response.json();
  video.playbackRate = parseFloat($("#speed").value);
  showCompare();
  drawRhythm(video.currentTime);
}

function cancelCount() {
  tapping = false;
  taps = data.session.human.tap_times || [];
  changeButtons(false);
  $("#sound-toggle").checked = soundBefore;
  $("#video").pause();
  drawRhythm($("#video").currentTime);
}

function compareTaps() {
  if (!taps.length || !drops.length) return null;
  var limit = medianGap ? Math.min(0.25, 0.45 * medianGap) : 0.2;
  var pairs = [];
  drops.forEach(function (d, i) {
    taps.forEach(function (t, j) {
      pairs.push([Math.abs(t - d), i, j]);
    });
  });
  pairs.sort(function (a, b) { return a[0] - b[0]; });

  var ai = new Set();
  var human = new Set();
  pairs.forEach(function (pair) {
    var diff = pair[0], i = pair[1], j = pair[2];
    if (diff <= limit && !ai.has(i) && !human.has(j)) {
      ai.add(i);
      human.add(j);
    }
  });
  return { ai: ai, human: human, tol: limit };
}

function showCompare() {
  var human = data.session.human;
  var box = $("#eval");
  var aiCount = data.summary.rate.total_drops;
  if (data.summary.flow.observation === "insufficient_visibility") aiCount = null;

  if (human.count == null) {
    box.className = "eval muted";
    box.textContent = 'No human count yet. Use "Count it yourself".';
    return;
  }

  var match = compareTaps();
  var matched = match ? match.ai.size : 0;
  var diff = aiCount == null ? null : aiCount - human.count;
  var diffText = "–";
  if (diff != null) diffText = (diff > 0 ? "+" : "") + diff;

  box.className = "eval";
  box.innerHTML =
    '<div class="eval-row"><span>AI count</span><strong>' + (aiCount == null ? "abstained" : aiCount) + "</strong></div>" +
    '<div class="eval-row"><span>Your count</span><strong>' + human.count + '</strong> <span class="muted small">at ' + human.playback_rate + "× speed</span></div>" +
    '<div class="eval-row"><span>Count error (AI − you)</span><strong>' + diffText + "</strong></div>" +
    '<div class="eval-row"><span>Matched in time</span><strong>' + matched + '</strong> <span class="muted small">±' + (match ? match.tol.toFixed(2) : "–") + " s</span></div>" +
    '<div class="eval-row"><span>AI-only / you-only</span><strong>' + (drops.length - matched) + " / " + (human.count - matched) + "</strong></div>" +
    '<p class="muted small">Orange marks on the rhythm strip are unmatched. Look at those moments in the video to see who was right.</p>';
}

$("#reprocess-btn").addEventListener("click", tryAgain);
$("#tap-start").addEventListener("click", startCount);
$("#tap-btn").addEventListener("click", addTap);
$("#tap-cancel").addEventListener("click", cancelCount);

document.addEventListener("keydown", function (e) {
  if (tapping && (e.code === "Space" || e.key === " ")) {
    e.preventDefault();
    addTap();
  }
});

window.addEventListener("resize", function () {
  if (data) drawCharts($("#video").currentTime);
});

checkStatus();
