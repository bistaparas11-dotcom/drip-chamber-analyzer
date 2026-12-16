"""End-to-end video analysis pipeline.

Pass 1 (AI): YOLO26s-seg + ByteTrack over every frame. Stores per-frame detections
            (chamber box, liquid-level mask top, droplets with track IDs).
Analysis:   drop counter -> drip-rate -> infusion-rate -> liquid level -> flow observations.
Pass 2:     render an annotated H.264 MP4 (browser-playable) from the stored detections.

No frame striding: a falling drop is visible for only ~8-11 frames at 60 fps.
"""

from __future__ import annotations

import json
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

import cv2
import numpy as np

from . import anomaly_detector, drip_rate, infusion_rate, liquid_level, visibility
from .drop_counter import CounterConfig, DropCounter

CLS_BOTTLE, CLS_CHAMBER, CLS_LEVEL, CLS_DROP = 0, 1, 2, 3
EXPECTED_CLASSES = {0: "IV bottle", 1: "Liquid Chamber", 2: "Liquid Level", 3: "droplets"}

# One analysis at a time: inference is CPU-heavy, and the tracker keeps state on the model.
MODEL_LOCK = threading.Lock()

ProgressCb = Callable[[float, str], None]


class VideoError(Exception):
    """The video cannot be opened or has no usable frames."""


@dataclass
class AnalysisConfig:
    drop_factor: float | None = None
    target_dpm: float | None = None
    tolerance_pct: float | None = 10.0
    no_flow_s: float = 5.0
    detection_conf: float = 0.20
    counter: CounterConfig = field(default_factory=CounterConfig)
    output_height: int = 1920      # native for 1080x1920 sources (was 960, looked soft)


def probe_video(path: str | Path) -> dict:
    cap = cv2.VideoCapture(str(path))
    if not cap.isOpened():
        raise VideoError("OpenCV could not open the video file.")
    fps = cap.get(cv2.CAP_PROP_FPS) or 0.0
    frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    w, h = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)), int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    ok, _ = cap.read()
    cap.release()
    if not ok or fps <= 0 or w <= 0:
        raise VideoError("The video has no readable frames.")
    return {"fps": fps, "frame_count": frames, "width": w, "height": h,
            "duration_s": frames / fps if frames else 0.0}


def load_model(weights: str | Path):
    from ultralytics import YOLO  # imported lazily: heavy

    model = YOLO(str(weights))
    names = {int(k): v for k, v in model.names.items()}
    if names != EXPECTED_CLASSES:
        raise RuntimeError(f"Unexpected model classes {names}; expected {EXPECTED_CLASSES}")
    return model


# Pass 1: detection + tracking --------------------------------------------------------

def _frame_record(idx: int, t: float, result) -> dict:
    rec = {"frame": idx, "t": round(t, 4), "chamber": None, "chamber_conf": 0.0,
           "chamber_candidates": [], "level_top": None, "level_poly": None, "level_box": None,
           "bottle": None, "droplets": []}
    boxes = result.boxes
    if boxes is None or len(boxes) == 0:
        return rec
    cls = boxes.cls.int().tolist()
    conf = boxes.conf.tolist()
    xyxy = boxes.xyxy.tolist()
    ids = boxes.id.int().tolist() if boxes.id is not None else [None] * len(cls)
    polys = result.masks.xy if result.masks is not None else [None] * len(cls)

    chambers = sorted([(conf[i], xyxy[i]) for i in range(len(cls)) if cls[i] == CLS_CHAMBER],
                      key=lambda c: -c[0])
    rec["chamber_candidates"] = [round(c, 3) for c, _ in chambers]
    if chambers:
        rec["chamber_conf"] = round(chambers[0][0], 3)
        rec["chamber"] = [round(v, 1) for v in chambers[0][1]]

    bottles = [(conf[i], xyxy[i]) for i in range(len(cls)) if cls[i] == CLS_BOTTLE]
    if bottles:
        rec["bottle"] = [round(v, 1) for v in max(bottles, key=lambda b: b[0])[1]]

    levels = [(conf[i], xyxy[i], polys[i]) for i in range(len(cls)) if cls[i] == CLS_LEVEL]
    if levels:
        c, box, poly = max(levels, key=lambda lv: lv[0])
        rec["level_box"] = [round(v, 1) for v in box]
        if poly is not None and len(poly) >= 3:
            rec["level_top"] = round(float(np.min(poly[:, 1])), 1)
            step = max(1, len(poly) // 40)  # keep the outline light
            rec["level_poly"] = [[round(float(x)), round(float(y))] for x, y in poly[::step]]
        else:
            rec["level_top"] = round(box[1], 1)

    for i in range(len(cls)):
        if cls[i] == CLS_DROP:
            x0, y0, x1, y1 = xyxy[i]
            rec["droplets"].append({"id": ids[i], "cx": round((x0 + x1) / 2, 1),
                                    "cy": round((y0 + y1) / 2, 1), "conf": round(conf[i], 3),
                                    "box": [round(v) for v in xyxy[i]]})
    return rec


def run_detection(video_path, weights, tracker_cfg, conf: float, fps: float,
                  total_frames: int, progress: ProgressCb | None = None) -> list[dict]:
    model = load_model(weights)
    records = []
    stream = model.track(source=str(video_path), stream=True, tracker=str(tracker_cfg),
                         conf=conf, verbose=False, persist=False)
    for idx, result in enumerate(stream):
        records.append(_frame_record(idx, idx / fps, result))
        if progress and total_frames:
            progress(min(0.85, 0.05 + 0.80 * (idx + 1) / total_frames), "detecting")
    return records


# Analysis ----------------------------------------------------------------------------

def analyse(records: list[dict], fps: float, cfg: AnalysisConfig) -> dict:
    counter = DropCounter(fps, cfg.counter)
    vis_cfg = visibility.VisibilityConfig()
    statuses, scores, raw_heights = [], [], []

    for rec in records:
        score = visibility.frame_score(rec["chamber_candidates"], vis_cfg)
        status = visibility.frame_status(score, vis_cfg)
        rec["visibility"], rec["visibility_score"] = status, score
        scores.append(score)
        statuses.append(status)
        chamber = rec["chamber"] if status == visibility.GOOD else None
        events = counter.update(rec["frame"], chamber,
                                [(d["id"], d["cx"], d["cy"]) for d in rec["droplets"]])
        rec["new_events"] = [e.event_id for e in events]
        raw_heights.append(liquid_level.relative_height(chamber, rec["level_top"]))

    smooth = liquid_level.rolling_median(raw_heights, window=max(3, int(fps / 4) | 1))
    for rec, h in zip(records, smooth):
        rec["liquid_rel"] = None if h is None else round(h, 4)

    duration = len(records) / fps
    timestamps = [e.timestamp for e in counter.events]
    rate = drip_rate.summarise(timestamps, duration)
    flow = anomaly_detector.evaluate(
        timestamps, statuses, fps, duration, cfg.target_dpm, cfg.tolerance_pct, rate["rolling"],
        anomaly_detector.AnomalyConfig(no_flow_s=cfg.no_flow_s))

    trusted_rate = flow["rate_dpm"] if flow["observation"] != anomaly_detector.LOW_VIS else None
    return {
        "events": [e.as_dict() for e in counter.events],
        "rate": rate,
        "flow": flow,
        "infusion": {
            "drop_factor": cfg.drop_factor,
            "estimated_ml_per_hour": infusion_rate.estimated_ml_per_hour(trusted_rate, cfg.drop_factor),
        },
        "liquid": liquid_level.summarise(smooth),
        "visibility": {
            "visible_fraction": flow["visible_fraction"],
            "mean_score": round(sum(scores) / len(scores), 3) if scores else 0.0,
        },
        "counter_diagnostics": {
            "merged_duplicates": counter.merged_duplicates,
            "rejected_reassociation_jumps": counter.rejected_jumps,
            "config": vars(cfg.counter),
        },
    }


# Pass 2: annotated video --------------------------------------------------------------

GREEN, AMBER, CYAN, WHITE, RED, GREY = (120, 220, 90), (40, 180, 255), (230, 200, 60), (245, 245, 245), (70, 70, 235), (150, 150, 150)


def render_annotated(video_path, out_path, records, analysis, fps, out_h: int = 1920,
                     progress: ProgressCb | None = None) -> Path:
    import imageio_ffmpeg

    cap = cv2.VideoCapture(str(video_path))
    w, h = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)), int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    scale = min(1.0, out_h / h)
    ow, oh = int(w * scale) // 2 * 2, int(h * scale) // 2 * 2
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    writer = imageio_ffmpeg.write_frames(str(out_path), (ow, oh), fps=fps, codec="libx264",
                                         pix_fmt_out="yuv420p", quality=7, macro_block_size=2,
                                         output_params=["-movflags", "+faststart"])
    writer.send(None)

    events = analysis["events"]
    event_frames = {e["frame"]: e for e in events}
    counted_tracks = {e["track_id"] for e in events}
    rolling = analysis["rate"]["rolling"]
    flash_until, count = -1, 0
    try:
        for rec in records:
            ok, frame = cap.read()
            if not ok:
                break
            if rec["frame"] in event_frames:
                count = event_frames[rec["frame"]]["event_id"]
                flash_until = rec["frame"] + int(fps * 0.15)
            _draw(frame, rec, counted_tracks, rec["frame"] <= flash_until)
            frame = cv2.resize(frame, (ow, oh), interpolation=cv2.INTER_AREA)
            _hud(frame, rec, count, _rate_at(rolling, rec["t"]), scale)
            writer.send(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB).tobytes())
            if progress and records:
                progress(0.85 + 0.14 * (rec["frame"] + 1) / len(records), "rendering")
    finally:
        writer.close()
        cap.release()
    return out_path


def _rate_at(rolling, t):
    best = None
    for p in rolling:
        if p["t"] <= t + 1e-9:
            best = p["dpm"]
        else:
            break
    return best


def _draw(frame, rec, counted_tracks, flash):
    good = rec.get("visibility") == visibility.GOOD
    if rec["chamber"]:
        x0, y0, x1, y1 = map(int, rec["chamber"])
        cv2.rectangle(frame, (x0, y0), (x1, y1), CYAN if good else RED, 6 if flash else 3)
        cv2.putText(frame, f"chamber {rec['chamber_conf']:.2f}", (x0, max(30, y0 - 12)),
                    cv2.FONT_HERSHEY_SIMPLEX, 1.1, CYAN if good else RED, 2, cv2.LINE_AA)
    if rec["bottle"]:
        x0, y0, x1, y1 = map(int, rec["bottle"])
        cv2.rectangle(frame, (x0, y0), (x1, y1), GREY, 2)
    if rec["level_poly"]:
        cv2.polylines(frame, [np.array(rec["level_poly"], dtype=np.int32)], True, AMBER, 3)
    elif rec["level_box"]:
        x0, y0, x1, y1 = map(int, rec["level_box"])
        cv2.rectangle(frame, (x0, y0), (x1, y1), AMBER, 2)
    for d in rec["droplets"]:
        x0, y0, x1, y1 = d["box"]
        colour = GREEN if d["id"] in counted_tracks else WHITE
        cv2.rectangle(frame, (x0, y0), (x1, y1), colour, 2)
        cv2.putText(frame, f"#{d['id']}", (x1 + 6, y0 + 18), cv2.FONT_HERSHEY_SIMPLEX, 0.8,
                    colour, 2, cv2.LINE_AA)


def _hud(frame, rec, count, rate, scale):
    h, w = frame.shape[:2]
    k = w / 540.0  # text and bar sizes were designed for a 540 px wide frame
    font = cv2.FONT_HERSHEY_SIMPLEX
    cv2.rectangle(frame, (0, 0), (w, int(70 * k)), (25, 25, 25), -1)
    rate_txt = f"{rate:.0f}/min" if rate else "--"
    cv2.putText(frame, f"drops {count}   rate {rate_txt}   t {rec['t']:.2f}s", (int(12 * k), int(30 * k)),
                font, 0.7 * k, WHITE, max(1, int(2 * k)), cv2.LINE_AA)
    good = rec.get("visibility") == visibility.GOOD
    vis_txt = f"AI sees chamber: {rec.get('visibility_score', 0):.2f}"
    cv2.putText(frame, vis_txt, (int(12 * k), int(58 * k)), font, 0.6 * k, GREEN if good else RED,
                max(1, int(2 * k)), cv2.LINE_AA)
    if not good:
        cv2.rectangle(frame, (0, h - int(50 * k)), (w, h), (30, 30, 140), -1)
        cv2.putText(frame, "LOW VISIBILITY - measurement paused", (int(12 * k), h - int(18 * k)),
                    font, 0.65 * k, WHITE, max(1, int(2 * k)), cv2.LINE_AA)


# Orchestration -------------------------------------------------------------------------

def process_video(video_path, out_dir, weights, tracker_cfg, cfg: AnalysisConfig,
                  progress: ProgressCb | None = None) -> dict:
    """Run the full pipeline. Writes detections.json, analysis.json and annotated.mp4 into out_dir."""
    meta = probe_video(video_path)
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    with MODEL_LOCK:
        if progress:
            progress(0.02, "loading model")
        records = run_detection(video_path, weights, tracker_cfg, cfg.detection_conf,
                                meta["fps"], meta["frame_count"], progress)
    if not records:
        raise VideoError("No frames were processed.")
    analysis = analyse(records, meta["fps"], cfg)
    analysis["video"] = {**meta, "frames_processed": len(records)}
    (out_dir / "detections.json").write_text(json.dumps(records), encoding="utf-8")
    annotated = render_annotated(video_path, out_dir / "annotated.mp4", records, analysis,
                                 meta["fps"], cfg.output_height, progress)
    analysis["per_frame"] = [
        {"t": r["t"], "vis": r["visibility_score"], "liquid": r["liquid_rel"],
         "n_drop_dets": len(r["droplets"])} for r in records]
    (out_dir / "analysis.json").write_text(json.dumps(analysis, indent=1), encoding="utf-8")
    analysis["annotated_path"] = str(annotated)
    return analysis
