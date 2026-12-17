var allowed = [".mp4", ".mov", ".avi", ".mkv", ".m4v", ".webm"];
var maxMb = 200;
var file = null;

var form = document.getElementById("upload-form");
var zone = document.getElementById("dropzone");
var input = document.getElementById("file-input");
var idleBox = document.querySelector(".dz-idle");
var fileBox = document.querySelector(".dz-file");
var submitBtn = document.getElementById("submit-btn");
var errorText = document.getElementById("form-error");
var progressBox = document.getElementById("upload-progress");
var bar = progressBox.querySelector(".bar");
var label = progressBox.querySelector(".progress-label");
var factorSelect = document.getElementById("drop-factor-select");
var factorCustom = document.getElementById("drop-factor-custom");

function getSize(bytes) {
  if (bytes > 1048576) {
    return (bytes / 1048576).toFixed(1) + " MB";
  }
  return (bytes / 1024).toFixed(0) + " KB";
}

function showError(message) {
  errorText.textContent = message;
  errorText.hidden = !message;
}

function setFile(f) {
  showError("");
  if (!f) {
    file = null;
    input.value = "";
    idleBox.hidden = false;
    fileBox.hidden = true;
    submitBtn.disabled = true;
    return;
  }
  var ext = f.name.slice(f.name.lastIndexOf(".")).toLowerCase();
  if (!allowed.includes(ext)) {
    showError('"' + f.name + '" is not a supported video (' + allowed.join(", ") + ").");
    return;
  }
  if (f.size > maxMb * 1048576) {
    showError("File is " + getSize(f.size) + ", which is over the " + maxMb + " MB limit.");
    return;
  }
  file = f;
  document.getElementById("file-name").textContent = f.name;
  document.getElementById("file-size").textContent = getSize(f.size);
  idleBox.hidden = true;
  fileBox.hidden = false;
  submitBtn.disabled = false;
}

function onDrag(e) {
  e.preventDefault();
  zone.classList.add("over");
}

function offDrag(e) {
  e.preventDefault();
  zone.classList.remove("over");
}

zone.addEventListener("click", function (e) {
  if (!e.target.closest("button")) {
    input.click();
  }
});

zone.addEventListener("keydown", function (e) {
  if (e.key === "Enter" || e.key === " ") {
    e.preventDefault();
    input.click();
  }
});

zone.addEventListener("dragenter", onDrag);
zone.addEventListener("dragover", onDrag);
zone.addEventListener("dragleave", offDrag);
zone.addEventListener("drop", function (e) {
  offDrag(e);
  if (e.dataTransfer.files.length) {
    setFile(e.dataTransfer.files[0]);
  }
});

input.addEventListener("change", function () {
  setFile(input.files[0]);
});

document.getElementById("file-remove").addEventListener("click", function (e) {
  e.stopPropagation();
  setFile(null);
});

factorSelect.addEventListener("change", function () {
  factorCustom.hidden = factorSelect.value !== "custom";
});

function showFail(message) {
  progressBox.hidden = true;
  submitBtn.disabled = false;
  showError(message);
}

form.addEventListener("submit", function (e) {
  e.preventDefault();
  if (!file) {
    showError("Choose a video first.");
    return;
  }

  var data = new FormData();
  data.append("video", file);
  data.append("session_name", form.elements["session_name"].value);
  data.append("target_dpm", form.elements["target_dpm"].value);
  data.append("tolerance_pct", form.elements["tolerance_pct"].value);
  data.append("no_flow_s", form.elements["no_flow_s"].value);
  if (factorSelect.value === "custom") {
    data.append("drop_factor", factorCustom.value);
  } else {
    data.append("drop_factor", factorSelect.value);
  }

  var request = new XMLHttpRequest();
  request.open("POST", "/api/sessions/");
  request.setRequestHeader("X-CSRFToken", document.querySelector("[name=csrfmiddlewaretoken]").value);
  progressBox.hidden = false;
  submitBtn.disabled = true;

  request.upload.onprogress = function (event) {
    if (!event.lengthComputable) return;
    var percent = Math.round((event.loaded / event.total) * 100);
    bar.style.width = percent + "%";
    label.textContent = "Uploading " + percent + "%";
  };

  request.onload = function () {
    var body = {};
    try {
      body = JSON.parse(request.responseText);
    } catch (err) {
      console.log(err);
    }
    if (request.status === 201) {
      label.textContent = "Uploaded. Starting analysis…";
      window.location.href = "/sessions/" + body.id + "/";
    } else {
      showFail(body.error || "Upload failed (HTTP " + request.status + ").");
    }
  };

  request.onerror = function () {
    showFail("Network error during upload.");
  };

  request.send(data);
});
