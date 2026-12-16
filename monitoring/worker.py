"""Background processing for a monitoring session.

Single-user prototype: one daemon thread per job, serialised by MODEL_LOCK inside the
pipeline. A production system would use a job queue (e.g. Celery/RQ) and a server DB.
"""

from __future__ import annotations

import logging
import threading
import traceback
from pathlib import Path

from django.conf import settings
from django.db import close_old_connections, transaction
from django.utils import timezone

from .models import Alert, DropEvent, Measurement, MonitoringSession
from .services import infusion_rate
from .services.video_processor import AnalysisConfig, VideoError, process_video

log = logging.getLogger(__name__)


def start_processing(session_id: int) -> threading.Thread:
    t = threading.Thread(target=run_session, args=(session_id,), daemon=True,
                         name=f"drip-session-{session_id}")
    t.start()
    return t


def output_dir(session: MonitoringSession) -> Path:
    return Path(settings.MEDIA_ROOT) / "processed" / f"session_{session.pk}"


def run_session(session_id: int) -> None:
    close_old_connections()
    try:
        session = MonitoringSession.objects.get(pk=session_id)
        _run(session)
    except Exception as exc:  # report every failure in the UI rather than dying silently
        log.exception("processing failed")
        msg = str(exc) if isinstance(exc, VideoError) else f"{type(exc).__name__}: {exc}"
        MonitoringSession.objects.filter(pk=session_id).update(
            status=MonitoringSession.Status.FAILED, error=msg,
            stage="failed")
        log.debug(traceback.format_exc())
    finally:
        close_old_connections()


def _run(session: MonitoringSession) -> None:
    MonitoringSession.objects.filter(pk=session.pk).update(
        status=MonitoringSession.Status.PROCESSING, progress=0.0, stage="queued", error="")
    last = {"p": -1.0}

    def progress(frac: float, stage: str) -> None:
        if frac - last["p"] >= 0.02 or stage != last.get("s"):
            MonitoringSession.objects.filter(pk=session.pk).update(progress=round(frac, 3), stage=stage)
            last["p"], last["s"] = frac, stage

    cfg = AnalysisConfig(
        drop_factor=session.drop_factor,
        target_dpm=session.target_drops_per_minute,
        tolerance_pct=session.tolerance_percent,
        no_flow_s=session.no_flow_seconds,
        detection_conf=settings.DRIP_DETECTION_CONF,
    )
    out = output_dir(session)
    result = process_video(session.uploaded_video.path, out, settings.DRIP_MODEL_PATH,
                           settings.DRIP_TRACKER_CONFIG, cfg, progress)
    save_results(session, result)


@transaction.atomic
def save_results(session: MonitoringSession, result: dict) -> None:
    session.drop_events.all().delete()
    session.alerts.all().delete()
    session.measurements.all().delete()

    DropEvent.objects.bulk_create([
        DropEvent(session=session, event_number=e["event_id"], event_timestamp=e["timestamp_seconds"],
                  frame=e["frame"], track_id=e["track_id"]) for e in result["events"]])

    Alert.objects.bulk_create([
        Alert(session=session, alert_type=a["alert_type"], message=a["message"],
              start_seconds=a["start_s"], end_seconds=a["end_s"], evidence=a["evidence"])
        for a in result["flow"]["alerts"]])

    per_frame = result["per_frame"]
    fps = result["video"]["fps"]
    events_t = [e["timestamp_seconds"] for e in result["events"]]
    gated = result["flow"]["observation"] == "insufficient_visibility"
    rows = []
    for point in result["rate"]["rolling"]:
        idx = min(len(per_frame) - 1, int(point["t"] * fps))
        pf = per_frame[idx]
        dpm = None if gated else point["dpm"]
        rows.append(Measurement(
            session=session, timestamp_seconds=point["t"],
            total_drops=sum(1 for t in events_t if t <= point["t"]),
            drops_per_minute=dpm,
            estimated_ml_per_hour=infusion_rate.estimated_ml_per_hour(dpm, session.drop_factor),
            relative_liquid_height=pf["liquid"],
            quality_status="good" if pf["vis"] >= 0.6 else "poor",
            visibility_score=pf["vis"]))
    Measurement.objects.bulk_create(rows)

    summary = {k: v for k, v in result.items() if k not in ("per_frame", "annotated_path")}
    summary["rate"] = {k: v for k, v in result["rate"].items() if k != "rolling"}
    summary["per_frame_visibility"] = [round(p["vis"], 2) for p in per_frame]

    v = result["video"]
    rel = Path(result["annotated_path"]).relative_to(Path(settings.MEDIA_ROOT)).as_posix()
    MonitoringSession.objects.filter(pk=session.pk).update(
        status=MonitoringSession.Status.COMPLETED, progress=1.0, stage="done",
        annotated_video=rel, summary=summary, fps=v["fps"], frame_count=v["frames_processed"],
        duration_s=v["frames_processed"] / v["fps"], width=v["width"], height=v["height"],
        completed_at=timezone.now())
