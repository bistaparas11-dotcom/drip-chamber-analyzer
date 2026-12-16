// Dashboard: polling, results, synced sonification, rhythm strip, tap-to-count, alerts.
(function () {
  "use strict";
  const app = document.getElementById("app");
  const id = app.dataset.session;
  const $ = (sel) => document.querySelector(sel);
  const csrf = () => document.querySelector("[name=csrfmiddlewaretoken]").value;
  const fmt = (v, d = 0) => (v == null || Number.isNaN(v) ? "–" : Number(v).toFixed(d));
  const VIS_GOOD = 0.6;

  let data = null;          // results payload
  let events = [];          // AI drop timestamps (s)
  let visibility = [];      // per-frame visibility score
  let fps = 30;
  let duration = 1;
  let medianInterval = null;
  let nextEvent = 0;        // index of the next AI event to sonify
  let lastT = 0;
  let taps = [];
  let tapping = false;

  let lastProgress = -1, lastProgressAt = Date.now();
  // Processing / polling -------------------------------------------------------------------
  async function poll() {
    const r = await fetch(`/api/sessions/${id}/progress/`);
    const p = await r.json();
    setStatus(p.status);
    if (p.status === "completed") return loadResults();
    $("#processing").hidden = false;
    const pct = Math.round((p.progress || 0) * 100);
    $("#processing .bar").style.width = pct + "%";
    $("#processing .progress-label").textContent = `${pct}% · ${p.stage || "queued"}`;
    if (p.status === "failed") {
      $("#failed-msg").hidden = false;
      $("#failed-msg").textContent = "Processing failed: " + (p.error || "unknown error");
      $("#reprocess-btn").hidden = false;
      return;
    }
    if (p.status === "uploaded") { $("#reprocess-btn").hidden = false; $("#reprocess-btn").textContent = "Start analysis"; }
    // If progress hasn't moved for 60 s (e.g. the server restarted mid-job), offer a restart.
    if (p.progress !== lastProgress) { lastProgress = p.progress; lastProgressAt = Date.now(); }
    else if (Date.now() - lastProgressAt > 60000) {
      $("#reprocess-btn").hidden = false; $("#reprocess-btn").textContent = "Progress stalled: restart analysis";
    }
    setTimeout(poll, 1000);
  }

  function setStatus(s) {
    const pill = $("#status-pill");
    pill.textContent = s;
    pill.className = "pill pill-" + s;
  }

  $("#reprocess-btn").addEventListener("click", async () => {
    $("#failed-msg").hidden = true;
    $("#reprocess-btn").hidden = true;
    await fetch(`/api/sessions/${id}/process/`, { method: "POST", headers: { "X-CSRFToken": csrf() } });
    poll();
  });

  // Results ---------------------------------------------------------------------------------
  async function loadResults() {
    const r = await fetch(`/api/sessions/${id}/results/`);
    data = await r.json();
    const s = data.summary;
    events = (s.events || []).map((e) => e.timestamp_seconds);
    visibility = s.per_frame_visibility || [];
    fps = s.video.fps;
    duration = data.session.video.duration_s || s.video.duration_s;
    medianInterval = s.rate.median_interval_s;
    taps = data.session.human.tap_times || [];

    $("#processing").hidden = true;
    $("#results").hidden = false;
    renderObservation(s.flow);
    renderStats(s);
    renderAlerts();
    renderEval();
    renderCharts(null);
    setupVideo();
    const base = `/api/sessions/${id}`;
    $("#dl-events").href = `${base}/csv/events/`;
    $("#dl-meas").href = `${base}/csv/measurements/`;
    $("#dl-alerts").href = `${base}/csv/alerts/`;
    $("#dl-report").href = `/sessions/${id}/report/`;
    const d = s.counter_diagnostics;
    $("#diag").textContent = `Counter: min descent ${d.config.min_descent} of chamber height within ${d.config.window_s}s, ` +
      `≥${d.config.min_down_steps} downward steps; ${d.rejected_reassociation_jumps} tracker re-association jumps rejected, ` +
      `${d.merged_duplicates} duplicate detections merged.`;
  }

  function renderObservation(flow) {
    const el = $("#observation");
    el.className = "observation-banner obs-" + flow.observation;
    el.querySelector(".obs-label").textContent = flow.label;
    let sub = "";
    if (flow.bounds) sub = `Configured range ${flow.bounds[0]}–${flow.bounds[1]} drops/min.`;
    if (flow.observation === "insufficient_visibility")
      sub = `The chamber was clearly visible in only ${(flow.visible_fraction * 100).toFixed(0)}% of frames, so the AI gives no measurement rather than a guess.`;
    el.querySelector(".obs-sub").textContent = sub;
  }

  function renderStats(s) {
    const gated = s.flow.observation === "insufficient_visibility";
    $("#s-total").textContent = gated ? "?" : s.rate.total_drops;
    $("#s-rate").textContent = gated ? "?" : fmt(s.flow.rate_dpm, 0);
    $("#s-rate-sub").textContent = gated ? "abstained: low visibility" :
      `drops/min (median interval) · count/time ${fmt(s.rate.count_rate_dpm, 0)}`;
    const ml = s.infusion.estimated_ml_per_hour;
    $("#s-ml").textContent = ml == null ? "–" : fmt(ml, 0);
    $("#s-ml-sub").textContent = s.infusion.drop_factor ? `mL/hour at ${s.infusion.drop_factor} drops/mL` :
      "mL/hour: enter a drop factor to estimate";
    $("#s-interval").textContent = gated ? "?" : fmt(s.rate.mean_interval_s, 3);
    $("#s-interval-sub").textContent = s.rate.interval_cv != null ? `seconds (mean) · variation ${(s.rate.interval_cv * 100).toFixed(0)}%` : "seconds (mean)";
    $("#s-liquid").textContent = s.liquid.measurable ? (s.liquid.median * 100).toFixed(0) + "%" : "not measurable";
    $("#s-vis").textContent = (s.visibility.visible_fraction * 100).toFixed(0) + "%";
    $("#s-vis-sub").textContent = `frames with chamber clearly seen · mean conf ${fmt(s.visibility.mean_score, 2)}`;
  }

  async function renderAlerts() {
    const r = await fetch(`/api/sessions/${id}/alerts/`);
    const { alerts } = await r.json();
    const ul = $("#alerts");
    ul.innerHTML = "";
    if (!alerts.length) {
      ul.innerHTML = '<li class="muted">No alerts raised for this clip.</li>';
      return;
    }
    alerts.forEach((a) => {
      const li = document.createElement("li");
      li.className = "alert alert-" + a.alert_type + (a.acknowledged ? " ack" : "");
      li.innerHTML = `<div><strong>${a.alert_type.replace(/_/g, " ")}</strong>
        <span class="muted">${a.start_s.toFixed(1)}–${a.end_s.toFixed(1)} s</span></div>
        <p></p>`;
      li.querySelector("p").textContent = a.message;
      const jump = document.createElement("button");
      jump.className = "btn btn-ghost btn-sm"; jump.textContent = "Show";
      jump.onclick = () => { const v = $("#video"); v.currentTime = a.start_s; resync(); };
      li.querySelector("div").appendChild(jump);
      if (!a.acknowledged) {
        const ack = document.createElement("button");
        ack.className = "btn btn-ghost btn-sm"; ack.textContent = "Acknowledge";
        ack.onclick = async () => {
          await fetch(`/api/sessions/${id}/alerts/${a.id}/ack/`, { method: "POST", headers: { "X-CSRFToken": csrf() } });
          renderAlerts();
        };
        li.querySelector("div").appendChild(ack);
      }
      ul.appendChild(li);
    });
  }

  // Charts ----------------------------------------------------------------------------------
  function poorRuns() {
    const runs = []; let start = null;
    visibility.concat([1]).forEach((v, i) => {
      if (v < VIS_GOOD && start == null) start = i;
      if (v >= VIS_GOOD && start != null) { runs.push([start / fps, i / fps]); start = null; }
    });
    return runs;
  }

  function renderCharts(playhead) {
    const s = data.summary;
    const m = data.measurements;
    const bounds = s.flow.bounds;
    const shade = poorRuns();
    DripCharts.line($("#chart-rate"), {
      xMax: duration, playhead, band: bounds, shade,
      series: [{ points: m.map((p) => [p.timestamp_seconds, p.drops_per_minute]), color: DripCharts.colors.accent }],
      empty: "No trustworthy rate: too few drops or low visibility",
    });
    const iv = s.rate.intervals_s || [];
    DripCharts.bars($("#chart-intervals"), { values: iv, at: events.slice(1), xMax: duration, median: medianInterval });
    DripCharts.line($("#chart-liquid"), {
      xMax: duration, playhead, yMin: 0, yMax: 1, shade,
      series: [
        { points: m.map((p) => [p.timestamp_seconds, p.relative_liquid_height]), color: DripCharts.colors.accent2 },
        { points: m.map((p) => [p.timestamp_seconds, p.visibility_score]), color: "rgba(58,166,91,0.7)", width: 1 },
      ],
    });
    drawRhythm(playhead);
  }

  function drawRhythm(playhead) {
    DripCharts.rhythm($("#rhythm"), { duration, events, taps, visibility, playhead, matched: matchTaps() });
  }

  // Sonification ----------------------------------------------------------------------------
  let audio = null;
  // Browsers only allow audio after a user gesture, so create/resume the context inside click handlers.
  function unlockAudio() {
    audio = audio || new (window.AudioContext || window.webkitAudioContext)();
    if (audio.state === "suspended") audio.resume();
  }
  function plink(intervalBefore) {
    if (!$("#sound-toggle").checked || !audio) return;
    // Pitch encodes regularity: a drop exactly on the median interval plays A5.
    // A shorter gap (faster) is higher, a longer gap (slower) is lower, at 12 semitones per doubling.
    let semis = 0;
    if (intervalBefore && medianInterval) semis = Math.max(-12, Math.min(12, -12 * Math.log2(intervalBefore / medianInterval)));
    const freq = 880 * Math.pow(2, semis / 12);
    const t0 = audio.currentTime;
    const osc = audio.createOscillator();
    const gain = audio.createGain();
    osc.type = "sine";
    osc.frequency.setValueAtTime(freq * 1.5, t0);
    osc.frequency.exponentialRampToValueAtTime(freq, t0 + 0.03);
    gain.gain.setValueAtTime(0.0001, t0);
    gain.gain.exponentialRampToValueAtTime(0.35, t0 + 0.005);
    gain.gain.exponentialRampToValueAtTime(0.0001, t0 + 0.35);
    osc.connect(gain).connect(audio.destination);
    osc.start(t0);
    osc.stop(t0 + 0.4);
  }

  function pulse() {
    const p = $("#pulse");
    p.classList.remove("on");
    void p.offsetWidth;
    p.classList.add("on");
  }

  // Video sync (requestAnimationFrame: timeupdate is too coarse for ~0.27 s drop intervals) ---
  function setupVideo() {
    const v = $("#video");
    v.src = data.session.video.annotated_url || data.session.video.original_url;
    $("#source-select").onchange = (e) => {
      const t = v.currentTime;
      v.src = e.target.value === "annotated" ? data.session.video.annotated_url : data.session.video.original_url;
      v.currentTime = t;
    };
    $("#play-btn").onclick = () => {
      unlockAudio();
      if (v.paused) { v.play(); } else { v.pause(); }
    };
    v.onplay = () => { $("#play-btn").textContent = "Pause"; };
    v.onpause = () => { $("#play-btn").textContent = "Play"; };
    v.onseeked = resync;
    v.onended = () => { if (tapping) finishTapping(); };
    $("#speed").onchange = (e) => { v.playbackRate = parseFloat(e.target.value); };
    requestAnimationFrame(tick);
  }

  function resync() {
    const t = $("#video").currentTime;
    nextEvent = events.findIndex((e) => e > t);
    if (nextEvent < 0) nextEvent = events.length;
    lastT = t;
    updateLive(t);
  }

  function updateLive(t) {
    const done = events.filter((e) => e <= t).length;
    $("#s-live").textContent = `live: ${done} at ${t.toFixed(2)} s`;
    const fi = Math.min(visibility.length - 1, Math.floor(t * fps));
    $("#fog").hidden = !(fi >= 0 && visibility[fi] < VIS_GOOD);
    drawRhythm(t);
  }

  let lastChart = 0;
  function tick(now) {
    const v = $("#video");
    const t = v.currentTime;
    if (t < lastT - 0.05) resync();          // looped or jumped back
    while (nextEvent < events.length && events[nextEvent] <= t) {
      if (!tapping) {
        plink(nextEvent > 0 ? events[nextEvent] - events[nextEvent - 1] : null);
        pulse();
      }
      nextEvent++;
    }
    lastT = t;
    if (!v.paused) {
      updateLive(t);
      if (now - lastChart > 250) { renderCharts(t); lastChart = now; }
    }
    requestAnimationFrame(tick);
  }

  // Tap-to-count (human ground truth) -------------------------------------------------------
  let soundBeforeTapping = true;
  function startTapping() {
    const v = $("#video");
    unlockAudio();
    soundBeforeTapping = $("#sound-toggle").checked;
    taps = [];
    tapping = true;
    $("#tap-count").textContent = "0";
    $("#tap-btn").disabled = false;
    $("#tap-start").hidden = true;
    $("#tap-cancel").hidden = false;
    $("#sound-toggle").checked = false;   // don't let the AI's sound bias the human
    v.playbackRate = parseFloat($("#tap-speed").value);
    v.currentTime = 0;
    v.loop = false;
    resync();
    v.play();
    $("#tap-btn").focus();
  }

  function tap() {
    if (!tapping) return;
    taps.push(+$("#video").currentTime.toFixed(3));
    $("#tap-count").textContent = taps.length;
    drawRhythm($("#video").currentTime);
  }

  async function finishTapping() {
    tapping = false;
    $("#tap-btn").disabled = true;
    $("#tap-start").hidden = false;
    $("#tap-cancel").hidden = true;
    $("#tap-start").textContent = "Count again";
    $("#sound-toggle").checked = soundBeforeTapping;
    const v = $("#video");
    const r = await fetch(`/api/sessions/${id}/human-count/`, {
      method: "POST", headers: { "X-CSRFToken": csrf(), "Content-Type": "application/json" },
      body: JSON.stringify({ tap_times: taps, playback_rate: v.playbackRate }),
    });
    const human = await r.json();
    data.session.human = human;
    v.playbackRate = parseFloat($("#speed").value);
    renderEval();
    drawRhythm(v.currentTime);
  }

  function cancelTapping() {
    tapping = false;
    taps = data.session.human.tap_times || [];
    $("#tap-btn").disabled = true;
    $("#tap-start").hidden = false;
    $("#tap-cancel").hidden = true;
    $("#sound-toggle").checked = soundBeforeTapping;
    $("#video").pause();
    drawRhythm($("#video").currentTime);
  }

  $("#tap-start").addEventListener("click", startTapping);
  $("#tap-btn").addEventListener("click", tap);
  $("#tap-cancel").addEventListener("click", cancelTapping);
  document.addEventListener("keydown", (e) => {
    if (tapping && (e.code === "Space" || e.key === " ")) { e.preventDefault(); tap(); }
  });

  /** Greedy one-to-one matching of human taps to AI events within a tolerance window. */
  function matchTaps() {
    if (!taps.length || !events.length) return null;
    const tol = medianInterval ? Math.min(0.25, 0.45 * medianInterval) : 0.2;
    const ai = new Set(), human = new Set();
    const pairs = [];
    events.forEach((e, i) => pairs.push(...taps.map((t, j) => [Math.abs(t - e), i, j])));
    pairs.sort((a, b) => a[0] - b[0]);
    pairs.forEach(([d, i, j]) => { if (d <= tol && !ai.has(i) && !human.has(j)) { ai.add(i); human.add(j); } });
    return { ai, human, tol };
  }

  function renderEval() {
    const h = data.session.human;
    const el = $("#eval");
    const aiCount = data.summary.flow.observation === "insufficient_visibility" ? null : data.summary.rate.total_drops;
    if (h.count == null) { el.className = "eval muted"; el.textContent = 'No human count yet. Use "Count it yourself".'; return; }
    const m = matchTaps();
    const matched = m ? m.ai.size : 0;
    const err = aiCount == null ? null : aiCount - h.count;
    el.className = "eval";
    el.innerHTML = `
      <div class="eval-row"><span>AI count</span><strong>${aiCount == null ? "abstained" : aiCount}</strong></div>
      <div class="eval-row"><span>Your count</span><strong>${h.count}</strong> <span class="muted small">at ${h.playback_rate}× speed</span></div>
      <div class="eval-row"><span>Count error (AI − you)</span><strong>${err == null ? "–" : (err > 0 ? "+" : "") + err}</strong></div>
      <div class="eval-row"><span>Matched in time</span><strong>${matched}</strong> <span class="muted small">±${m ? m.tol.toFixed(2) : "–"} s</span></div>
      <div class="eval-row"><span>AI-only / you-only</span><strong>${events.length - matched} / ${h.count - matched}</strong></div>
      <p class="muted small">Orange marks on the rhythm strip are unmatched. Look at those moments in the video to see who was right.</p>`;
  }

  window.addEventListener("resize", () => data && renderCharts($("#video").currentTime));
  poll();
})();
