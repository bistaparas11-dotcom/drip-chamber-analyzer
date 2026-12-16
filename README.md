# DripSense

DripSense is a web app that watches a **recorded video** of an IV drip chamber. It finds the chamber, the liquid level and each falling drop, counts every drop once, and turns the drip into a **rhythm you can see and hear**. When it cannot see clearly, it **refuses to give a number** instead of guessing.


*How can a computer-vision system that watches an IV drip chamber show what it sees, and what it cannot see, so that the human carer stays the authority?*

![Dashboard with the annotated video, 12 confirmed drops, drip rate and alerts](docs/screenshots/dashboard.png)

## Contents
- [What you need](#what-you-need)
- [Install and run](#install-and-run)
- [How to use the app](#how-to-use-the-app)
- [Check your install works](#check-your-install-works)
- [Settings](#settings)
- [Troubleshooting](#troubleshooting)
- [How it works](#how-it-works)
- [Results and limitations](#results-and-limitations)
- [API](#api)
- [Credits and licences](#credits-and-licences)

## What you need
- **Python 3.14** (tested with 3.14 on Windows 11)
- **Git**, to download the project
- An internet connection for the first install (PyTorch is a large download)
- No GPU, database server or separate FFmpeg install

The trained model is included at `yolo-model/Dropmodel-2/weights/Droplets1best.pt`.

## Install and run

### Windows (PowerShell)
```powershell
git clone <repository-url>
cd drip-chamber-analyzer
py -3.14 -m venv venv
venv\Scripts\activate
python -m pip install -r requirements.txt
python manage.py migrate
python manage.py runserver --noreload
```

Then open **http://127.0.0.1:8000/** in your browser. Press `Ctrl+C` in the terminal to stop.

Keep `--noreload`. Without it, a code change restarts the server in the middle of an analysis and stops the job.

Next time, you only need to activate the environment and run the last command.

## How to use the app

1. **Upload a video.** Drag it onto the page (`.mp4`, `.mov`, `.avi`, `.mkv`, `.m4v` or `.webm`, up to 200 MB). A sample is in `media/inp/droplets.mp4`.
2. **Enter the settings.**

   | Field | What to enter |
   |---|---|
   | Drop factor (drops/mL) | The number on the infusion-set packaging. Leave as "Unknown" to skip mL/hour |
   | Target rate (drops/min) | Optional. You get an alert if the drip is outside it |
   | Tolerance (%) | How far from the target is still acceptable |
   | Flag "no drops" after (s) | How long without a drop before an alert |

3. **Wait.** It runs on the CPU, at roughly a quarter to half a second per video frame. A 3-second clip at 60 frames per second takes one to two minutes; a 1-minute clip can take 15 minutes or more. Start with short clips.
4. **Read the dashboard.** Play the video to see the AI's markings and hear a tone for each drop. Check the drop count, drip rate, visibility score and alerts.
5. **Check the AI yourself.** Press **Start counting**, then tap the button (or `Space`) each time a drop falls. The app compares your count with its own.
6. **Save the results.** Download the CSV files or open the printable session report.


## Check your install works
Run the sample clip from the command line. No web server or database is needed:
```bash
python manage.py analyze_video media/inp/droplets.mp4 --drop-factor 20 --target 200
```
It prints a JSON summary with **12 drops** at about **225 drops per minute**, and writes the annotated video to `media/cli/droplets/`.

Run the tests:
```bash
python manage.py test monitoring
```

## Settings
The app runs without any configuration. To change something, copy the example file and edit it:
```powershell
copy .env.example .env      # macOS/Linux: cp .env.example .env
```

| Variable | Default | Purpose |
|---|---|---|
| `DJANGO_SECRET_KEY` | development key | Django secret |
| `DJANGO_DEBUG` | `1` | Debug mode |
| `DJANGO_ALLOWED_HOSTS` | `127.0.0.1,localhost` | Allowed host names |
| `DRIP_MODEL_PATH` | `yolo-model/Dropmodel-2/weights/Droplets1best.pt` | Model weights |
| `DRIP_DETECTION_CONF` | `0.20` | Detection confidence threshold |
| `DRIP_MAX_UPLOAD_MB` | `200` | Upload size limit |

This is a single-user app for your own computer. It has **no login**, so do not put it on the internet or a shared network.

## Troubleshooting

| Problem | What to do |
|---|---|
| PowerShell will not run `activate` | Run `Set-ExecutionPolicy -Scope Process RemoteSigned`, then activate again |
| `pip install` cannot find a package version | Check `python --version` shows 3.14 |
| "That port is already in use" | Run `python manage.py runserver 127.0.0.1:8765 --noreload` and open that port |
| Analysis fails mentioning the model or `.pt` file | Check the weights file exists at the path above |
| Progress has stopped moving | The server probably restarted. Open the session and choose to restart the analysis |
| Linux: error mentioning `libGL` | Install your system's OpenGL library (for example `libgl1`) |

## How it works

```
Browser (plain HTML/CSS/JS) ──▶ Django JSON API ──▶ SQLite (sessions, events, measurements, alerts)
                                      │
                                      └─ background thread
                                         1. YOLO26s-seg + ByteTrack on every frame      (AI)
                                         2. count drops → rate → liquid level → alerts  (plain Python)
                                         3. write the annotated video
```

| Part | Where |
|---|---|
| Drop counting | `monitoring/services/drop_counter.py` |
| Drip rate and mL/hour | `monitoring/services/drip_rate.py`, `infusion_rate.py` |
| Chamber liquid height | `monitoring/services/liquid_level.py` |
| Visibility score and refusal to measure | `monitoring/services/visibility.py` |
| Alerts | `monitoring/services/anomaly_detector.py` |
| Video processing | `monitoring/services/video_processor.py` |
| Sound and timeline | `static/js/dashboard.js`, `static/js/charts.js` |
| Tests | `monitoring/tests/` |


## Results and limitations

| Video | Chamber visible | Result |
|---|---|---|
| Sample clip (60 fps, 3.4 s; appears to be the training video) | 100 % | 12 drops, 225 per minute |
| A second clip the model had not seen (not included) | 51 % | No measurement given |
| Heavily blurred copy of the sample clip | 0 % | No measurement given |

- All training, validation and test images come from one clip, so the reported score (box mAP50 0.958) is too optimistic. The model failed on the one new clip tried.
- The 60 % visibility cut-off was chosen after seeing that clip, and its 51 % result is close to it.
- Accuracy against a human count has not been established.
- mL/hour is only as good as the drop factor you enter and the drop count.
- Chamber liquid height is a relative image measure, not the fluid left in the bag.
- The camera cannot see the tubing, the cannula or the patient.

## API

| Method | Endpoint | Purpose |
|---|---|---|
| GET | `/` | Upload page |
| GET | `/sessions/<id>/` | Progress and dashboard |
| GET | `/sessions/<id>/report/` | Printable report |
| GET, POST | `/api/sessions/` | List sessions, or upload a video (`video`, `drop_factor`, `target_dpm`, `tolerance_pct`, `no_flow_s`, `session_name`) |
| GET | `/api/sessions/<id>/` | Session details |
| POST | `/api/sessions/<id>/process/` | Start the analysis again |
| GET | `/api/sessions/<id>/progress/` | Status, progress, stage, error |
| GET | `/api/sessions/<id>/results/` | Summary and time series |
| GET | `/api/sessions/<id>/events/` | Drop events |
| GET | `/api/sessions/<id>/alerts/` | Alerts |
| POST | `/api/sessions/<id>/alerts/<aid>/ack/` | Acknowledge an alert |
| POST | `/api/sessions/<id>/human-count/` | Save a human count: `{tap_times: [...], playback_rate}` |
| GET | `/api/sessions/<id>/csv/<events\|measurements\|alerts>/` | CSV export |
| GET | `/api/sessions/<id>/video/<annotated\|original>/` | Video, with seeking |
