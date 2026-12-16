// Upload page: drag-and-drop, validation, XHR upload with progress, redirect to dashboard.
(function () {
  "use strict";
  const ALLOWED = [".mp4", ".mov", ".avi", ".mkv", ".m4v", ".webm"];
  const MAX_MB = 200;

  const form = document.getElementById("upload-form");
  const zone = document.getElementById("dropzone");
  const input = document.getElementById("file-input");
  const idle = zone.querySelector(".dz-idle");
  const chosen = zone.querySelector(".dz-file");
  const nameEl = document.getElementById("file-name");
  const sizeEl = document.getElementById("file-size");
  const removeBtn = document.getElementById("file-remove");
  const submitBtn = document.getElementById("submit-btn");
  const errorEl = document.getElementById("form-error");
  const progress = document.getElementById("upload-progress");
  const dfSelect = document.getElementById("drop-factor-select");
  const dfCustom = document.getElementById("drop-factor-custom");
  let file = null;

  const csrf = () => document.querySelector("[name=csrfmiddlewaretoken]").value;
  const fmtSize = (b) => (b > 1048576 ? (b / 1048576).toFixed(1) + " MB" : (b / 1024).toFixed(0) + " KB");

  function showError(msg) {
    errorEl.textContent = msg;
    errorEl.hidden = !msg;
  }

  function setFile(f) {
    showError("");
    if (!f) {
      file = null;
      input.value = "";
      idle.hidden = false;
      chosen.hidden = true;
      submitBtn.disabled = true;
      return;
    }
    const ext = f.name.slice(f.name.lastIndexOf(".")).toLowerCase();
    if (!ALLOWED.includes(ext)) return showError(`"${f.name}" is not a supported video (${ALLOWED.join(", ")}).`);
    if (f.size > MAX_MB * 1048576) return showError(`File is ${fmtSize(f.size)}, which is over the ${MAX_MB} MB limit.`);
    file = f;
    nameEl.textContent = f.name;
    sizeEl.textContent = fmtSize(f.size);
    idle.hidden = true;
    chosen.hidden = false;
    submitBtn.disabled = false;
  }

  zone.addEventListener("click", (e) => { if (!e.target.closest("button")) input.click(); });
  zone.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); input.click(); } });
  input.addEventListener("change", () => setFile(input.files[0]));
  removeBtn.addEventListener("click", (e) => { e.stopPropagation(); setFile(null); });
  ["dragenter", "dragover"].forEach((ev) => zone.addEventListener(ev, (e) => { e.preventDefault(); zone.classList.add("over"); }));
  ["dragleave", "drop"].forEach((ev) => zone.addEventListener(ev, (e) => { e.preventDefault(); zone.classList.remove("over"); }));
  zone.addEventListener("drop", (e) => { if (e.dataTransfer.files.length) setFile(e.dataTransfer.files[0]); });

  dfSelect.addEventListener("change", () => { dfCustom.hidden = dfSelect.value !== "custom"; });

  form.addEventListener("submit", (e) => {
    e.preventDefault();
    if (!file) return showError("Choose a video first.");
    const data = new FormData();
    data.append("video", file);
    ["session_name", "target_dpm", "tolerance_pct", "no_flow_s"].forEach((n) => data.append(n, form.elements[n].value));
    const df = dfSelect.value === "custom" ? dfCustom.value : dfSelect.value;
    data.append("drop_factor", df);

    const xhr = new XMLHttpRequest();
    xhr.open("POST", "/api/sessions/");
    xhr.setRequestHeader("X-CSRFToken", csrf());
    progress.hidden = false;
    submitBtn.disabled = true;
    const bar = progress.querySelector(".bar");
    const label = progress.querySelector(".progress-label");
    xhr.upload.onprogress = (ev) => {
      if (!ev.lengthComputable) return;
      const p = Math.round((ev.loaded / ev.total) * 100);
      bar.style.width = p + "%";
      label.textContent = `Uploading ${p}%`;
    };
    xhr.onload = () => {
      let body = {};
      try { body = JSON.parse(xhr.responseText); } catch (_) { /* not JSON */ }
      if (xhr.status === 201) {
        label.textContent = "Uploaded. Starting analysis…";
        window.location.href = `/sessions/${body.id}/`;
      } else {
        progress.hidden = true;
        submitBtn.disabled = false;
        showError(body.error || `Upload failed (HTTP ${xhr.status}).`);
      }
    };
    xhr.onerror = () => { progress.hidden = true; submitBtn.disabled = false; showError("Network error during upload."); };
    xhr.send(data);
  });
})();
