# DripSense: an honest machine eye for the IV drip chamber

A full-stack computer-vision prototype (FGCT6020 · AI & Creativity, CV submission).
Upload a recorded video of an IV drip chamber. A custom **YOLO26s-seg** model and **ByteTrack** find the chamber, the liquid level and each falling drop.
The app counts every drop **once**, estimates the drip rate and infusion rate, and turns the stream into a **rhythm you can hear and see**.
Whenever the camera cannot see the chamber clearly, it **abstains** instead of guessing. A person can tap along to give a human count that the AI is measured against.

> **Research prototype, not a medical device.** All outputs are video-derived estimates for review by qualified staff. It never controls an infusion.

**Research question:** *How can a computer-vision system that watches an IV drip chamber show what it sees, and what it cannot see, so that the human carer stays the authority?*

## Features
| Feature | Where |
|---|---|
| Drag-and-drop upload with validation (type, size, readable by OpenCV) | `/` |
| Background processing with live progress | `/sessions/<id>/` |
| Annotated H.264 video: boxes, liquid-level mask outline, track IDs (counted drops in green), HUD with count, rate and visibility | dashboard |
| Motion-based drop counting (one count per physical drop) | `monitoring/services/drop_counter.py` |
| Drip rate (median interval and count/time), min/max, intervals, variation | `drip_rate.py` |
| Estimated mL/hour from a **user-entered** drop factor | `infusion_rate.py` |
| Relative chamber liquid height from the segmentation mask (smoothed) | `liquid_level.py` |
| Per-frame visibility score and abstention gate | `visibility.py` |
| Flow observations and alerts: below/above range, no-flow (only when visible), unverified gap, irregular timing, low visibility | `anomaly_detector.py` |
| **Sonification**: each confirmed drop plays a tone synced to the video. Pitch encodes regularity. Silence during low visibility | `static/js/dashboard.js` |
| **Rhythm strip**: AI drops, human taps and visibility on one timeline | `static/js/charts.js` |
| **Tap-to-count**: slowed replay, human taps stored as ground truth, AI-vs-human count error and time matching | dashboard |
| CSV downloads (events, measurements, alerts) and a printable session report | dashboard |

## Architecture
```
Browser (plain HTML/CSS/JS) ──fetch/XHR──▶ Django views (JSON API) ──▶ SQLite (sessions, events, measurements, alerts)
                                                 │
                                                 └─ thread ─▶ video_processor.process_video()
                                                              1. YOLO26s-seg + ByteTrack (every frame)   [AI]
                                                              2. DropCounter → drip_rate → infusion_rate
                                                                 → liquid_level → anomaly_detector        [pure Python, unit tested]
                                                              3. annotated.mp4 via OpenCV + ffmpeg (libx264)
```
The analysis services are pure Python (no torch), so they are unit-tested and can be re-run offline on the saved `detections.json`.

## Setup
```bash
# from F:\ai-applications\drip-chamber-analyzer, using the venv one level up (Python 3.14)
..\venv\Scripts\python -m pip install -r requirements.txt
copy .env.example .env            # then edit DJANGO_SECRET_KEY
..\venv\Scripts\python manage.py migrate
..\venv\Scripts\python manage.py runserver 127.0.0.1:8765 --noreload
```
Open http://127.0.0.1:8765/. (Port 8000 was already taken by another local server during development.)
`--noreload` matters: an auto-reload mid-job kills the background worker thread. If that happens, the dashboard offers "restart analysis" once progress stalls.

CLI pipeline, no web UI or database:
```bash
..\venv\Scripts\python manage.py analyze_video media/inp/droplets.mp4 --drop-factor 20 --target 200
```
Tests:
```bash
..\venv\Scripts\python manage.py test monitoring
```

### Environment variables (`.env`)
| Variable | Default | Purpose |
|---|---|---|
| `DJANGO_SECRET_KEY` | dev key | Django secret |
| `DJANGO_DEBUG` | `1` | debug mode |
| `DJANGO_ALLOWED_HOSTS` | `127.0.0.1,localhost` | hosts |
| `DRIP_MODEL_PATH` | `yolo-model/Dropmodel-2/weights/Droplets1best.pt` | YOLO weights |
| `DRIP_DETECTION_CONF` | `0.20` | detection confidence threshold |
| `DRIP_MAX_UPLOAD_MB` | `200` | upload limit |

## API
| Method | Endpoint | Purpose |
|---|---|---|
| GET | `/` | Upload page |
| GET | `/sessions/<id>/` | Processing view / dashboard |
| GET | `/sessions/<id>/report/` | Printable session report |
| GET, POST | `/api/sessions/` | List sessions / upload a video (multipart: `video`, `drop_factor`, `target_dpm`, `tolerance_pct`, `no_flow_s`, `session_name`) and start processing |
| GET | `/api/sessions/<id>/` | Session details |
| POST | `/api/sessions/<id>/process/` | (Re)start processing |
| GET | `/api/sessions/<id>/progress/` | Status, progress, stage, error |
| GET | `/api/sessions/<id>/results/` | Summary, measurement time series |
| GET | `/api/sessions/<id>/events/` | Drop events |
| GET | `/api/sessions/<id>/alerts/` | Alerts |
| POST | `/api/sessions/<id>/alerts/<aid>/ack/` | Acknowledge an alert |
| POST | `/api/sessions/<id>/human-count/` | JSON `{tap_times: [s...], playback_rate}`: human ground truth |
| GET | `/api/sessions/<id>/csv/<events\|measurements\|alerts>/` | CSV export |
| GET | `/api/sessions/<id>/video/<annotated\|original>/` | Video with HTTP Range support (seeking) |

All POSTs need the `X-CSRFToken` header.

## AI models and data
- **Model:** custom YOLO26s instance-segmentation model (`yolo26s-seg.pt` fine-tuned 30 epochs, imgsz 640, Google Colab). Ultralytics 8.4.227. Classes: `IV bottle`, `Liquid Chamber`, `Liquid Level`, `droplets`. Training record: `yolo-model/Dropmodel-2/`.
- **Tracker:** ByteTrack (Ultralytics implementation, default parameters: `monitoring/services/bytetrack_drip.yaml`).
- **Dataset:** Roboflow Universe `colab-use_/droplets-skayy` v1, CC BY 4.0. 158 images, ×3 augmentation, all from a single source clip.

## How counting works (and why not a counting line)
Phase 1 tracking showed long-lived *static* droplet tracks (the hanging drop at the tip, reflections) jittering in exactly the band where a horizontal counting line would sit. ByteTrack also re-attached lost IDs far below the chamber about 17 frames later.
A line-crossing counter would over-count, so a track is counted **once** when, in chamber-normalised coordinates (which cancel camera shake):
- it descends at least **2.2 %** of the chamber height within **0.25 s**;
- with at least **3** downward steps.

An update after a gap of more than 3 frames is rejected as a re-association jump. Events closer than 0.08 s are merged.
On the in-distribution clip the count is stable at 12 across `min_descent` 0.02–0.025 and `min_down_steps` 2–5 (`docs/evidence/02_*`).

## Results so far
| Clip | Visibility | AI drops | Rate | Outcome |
|---|---|---|---|---|
| `droplets.mp4` (60 fps, 3.4 s; appears to be the training source: matching clip ID, resolution and fps) | 100 % | 12 | 225 drops/min (median interval 0.267 s, CV 0.07) | measured |
| `droplets-2.mp4` (30 fps, 6.8 s, unseen footage) | 51 % | – | – | **abstained**: insufficient visual confidence |

Human counts (ground truth) are recorded in the app with tap-to-count. See `docs/evidence/`.

## Limitations
- Training, validation and test images come from a single clip, so the reported mAP (box mAP50 0.958) is optimistic. The model failed on the one unseen clip tested.
- The visibility gate's thresholds were set after seeing that clip, and its abstention there is borderline (51 % visible vs a 60 % cutoff; see evidence 02).
- CPU inference is ~0.26 s/frame (a 60 fps minute of video takes ~15 min). Processing uses one background thread and SQLite, which is fine for a single-user prototype only.
- mL/hour depends on the entered drop factor. Chamber liquid height is a relative image measure, not bag volume. The camera cannot see the tubing, the cannula or the patient.

## Credits
Ultralytics YOLO (AGPL-3.0), ByteTrack (Zhang et al., 2022), OpenCV, Django, PyTorch, imageio-ffmpeg/FFmpeg, Roboflow (dataset tooling, CC BY 4.0 dataset).
Built with AI assistance from **Claude Code (Anthropic)**. See `MEMORY.md` for the audit trail. Full references: `docs/references.md`.
