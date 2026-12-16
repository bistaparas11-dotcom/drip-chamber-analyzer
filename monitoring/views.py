"""Pages and the JSON API (contract documented in README.md)."""

from __future__ import annotations

import csv
import json
import mimetypes
import os
import re
from pathlib import Path

from django.conf import settings
from django.http import (FileResponse, Http404, HttpResponse, HttpResponseNotAllowed,
                         JsonResponse, StreamingHttpResponse)
from django.shortcuts import get_object_or_404, render
from django.views.decorators.http import require_GET, require_POST

from . import worker
from .models import Alert, MonitoringSession
from .services import anomaly_detector, infusion_rate
from .services.video_processor import VideoError, probe_video

# Pages ------------------------------------------------------------------------------------

def upload_page(request):
    recent = MonitoringSession.objects.all()[:8]
    return render(request, "monitoring/upload.html", {
        "recent": recent, "drop_factors": infusion_rate.COMMON_DROP_FACTORS,
        "max_mb": settings.MAX_UPLOAD_MB,
        "extensions": ", ".join(sorted(settings.ALLOWED_VIDEO_EXTENSIONS)),
    })


def dashboard_page(request, pk):
    session = get_object_or_404(MonitoringSession, pk=pk)
    return render(request, "monitoring/dashboard.html", {"session": session})


def report_page(request, pk):
    session = get_object_or_404(MonitoringSession, pk=pk)
    if session.status != MonitoringSession.Status.COMPLETED:
        raise Http404("Report available after processing completes.")
    return render(request, "monitoring/report.html", {
        "session": session, "s": session.summary, "events": session.drop_events.all(),
        "alerts": session.alerts.all(),
        "abs_error": _abs_error(session),
    })


# Helpers ----------------------------------------------------------------------------------

def _err(message, status=400, **extra):
    return JsonResponse({"error": message, **extra}, status=status)


def _float_or_none(value, name, lo=None, hi=None):
    if value in (None, ""):
        return None
    try:
        f = float(value)
    except (TypeError, ValueError):
        raise ValueError(f"{name} must be a number")
    if (lo is not None and f < lo) or (hi is not None and f > hi):
        raise ValueError(f"{name} must be between {lo} and {hi}")
    return f


def _abs_error(session):
    total = (session.summary.get("rate") or {}).get("total_drops")
    if session.human_count is None or total is None:
        return None
    return abs(total - session.human_count)


def session_json(s: MonitoringSession) -> dict:
    return {
        "id": s.pk,
        "session_name": s.session_name,
        "original_filename": s.original_filename,
        "status": s.status,
        "progress": s.progress,
        "stage": s.stage,
        "error": s.error,
        "config": {"drop_factor": s.drop_factor, "target_drops_per_minute": s.target_drops_per_minute,
                   "tolerance_percent": s.tolerance_percent, "no_flow_seconds": s.no_flow_seconds},
        "video": {"fps": s.fps, "frame_count": s.frame_count, "duration_s": s.duration_s,
                  "width": s.width, "height": s.height,
                  "annotated_url": f"/api/sessions/{s.pk}/video/annotated/" if s.annotated_video else None,
                  "original_url": f"/api/sessions/{s.pk}/video/original/"},
        "human": {"count": s.human_count, "tap_times": s.human_tap_times,
                  "playback_rate": s.human_playback_rate, "abs_error": _abs_error(s)},
        "created_at": s.created_at.isoformat(),
        "completed_at": s.completed_at.isoformat() if s.completed_at else None,
    }


# API --------------------------------------------------------------------------------------

def sessions_collection(request):
    if request.method == "GET":
        return JsonResponse({"sessions": [session_json(s) for s in MonitoringSession.objects.all()[:50]]})
    if request.method != "POST":
        return HttpResponseNotAllowed(["GET", "POST"])

    upload = request.FILES.get("video")
    if upload is None:
        return _err("No video file was uploaded (field name: 'video').")
    ext = Path(upload.name).suffix.lower()
    if ext not in settings.ALLOWED_VIDEO_EXTENSIONS:
        return _err(f"Unsupported file type '{ext}'. Allowed: {', '.join(sorted(settings.ALLOWED_VIDEO_EXTENSIONS))}.")
    if upload.size > settings.MAX_UPLOAD_MB * 1024 * 1024:
        return _err(f"File is larger than {settings.MAX_UPLOAD_MB} MB.")
    try:
        drop_factor = infusion_rate.validate_drop_factor(request.POST.get("drop_factor"))
        if request.POST.get("drop_factor") not in (None, "") and drop_factor is None:
            raise ValueError("drop factor must be between 1 and 100 drops/mL")
        target = _float_or_none(request.POST.get("target_dpm"), "target rate", 1, 1000)
        tolerance = _float_or_none(request.POST.get("tolerance_pct"), "tolerance", 0, 100)
        no_flow = _float_or_none(request.POST.get("no_flow_s"), "no-flow interval", 1, 600)
    except ValueError as exc:
        return _err(str(exc))

    session = MonitoringSession.objects.create(
        session_name=(request.POST.get("session_name") or "")[:120],
        uploaded_video=upload, original_filename=upload.name[:255],
        drop_factor=drop_factor, target_drops_per_minute=target,
        tolerance_percent=10.0 if tolerance is None else tolerance,
        no_flow_seconds=5.0 if no_flow is None else no_flow)
    try:
        probe_video(session.uploaded_video.path)
    except VideoError as exc:
        session.uploaded_video.delete(save=False)
        session.delete()
        return _err(f"Video could not be read: {exc}")

    if request.POST.get("autostart", "1") == "1":
        worker.start_processing(session.pk)
    return JsonResponse(session_json(session), status=201)


@require_GET
def session_detail(request, pk):
    return JsonResponse(session_json(get_object_or_404(MonitoringSession, pk=pk)))


@require_POST
def session_process(request, pk):
    s = get_object_or_404(MonitoringSession, pk=pk)
    if s.status == MonitoringSession.Status.PROCESSING and s.progress < 1:
        return _err("Already processing.", status=409)
    MonitoringSession.objects.filter(pk=pk).update(status=MonitoringSession.Status.PROCESSING,
                                                   progress=0, stage="queued", error="")
    worker.start_processing(pk)
    return JsonResponse({"status": "processing"}, status=202)


@require_GET
def session_progress(request, pk):
    s = get_object_or_404(MonitoringSession, pk=pk)
    return JsonResponse({"status": s.status, "progress": s.progress, "stage": s.stage, "error": s.error})


@require_GET
def session_results(request, pk):
    s = get_object_or_404(MonitoringSession, pk=pk)
    if s.status != MonitoringSession.Status.COMPLETED:
        return _err("Results not ready.", status=409, status_value=s.status)
    measurements = list(s.measurements.values(
        "timestamp_seconds", "total_drops", "drops_per_minute", "estimated_ml_per_hour",
        "relative_liquid_height", "quality_status", "visibility_score"))
    return JsonResponse({"session": session_json(s), "summary": s.summary, "measurements": measurements,
                         "observation_labels": anomaly_detector.LABELS})


@require_GET
def session_events(request, pk):
    s = get_object_or_404(MonitoringSession, pk=pk)
    return JsonResponse({"session_id": s.pk, "total_drops": s.drop_events.count(), "drop_events": [
        {"event_id": e.event_number, "timestamp_seconds": e.event_timestamp, "frame": e.frame,
         "track_id": e.track_id} for e in s.drop_events.all()]})


@require_GET
def session_alerts(request, pk):
    s = get_object_or_404(MonitoringSession, pk=pk)
    return JsonResponse({"alerts": [
        {"id": a.pk, "alert_type": a.alert_type, "message": a.message, "start_s": a.start_seconds,
         "end_s": a.end_seconds, "evidence": a.evidence, "acknowledged": a.acknowledged}
        for a in s.alerts.all()]})


@require_POST
def alert_acknowledge(request, pk, alert_id):
    a = get_object_or_404(Alert, pk=alert_id, session_id=pk)
    a.acknowledged = True
    a.save(update_fields=["acknowledged"])
    return JsonResponse({"id": a.pk, "acknowledged": True})


@require_POST
def human_count(request, pk):
    """Store a human tap-count (ground truth for evaluating the AI count)."""
    s = get_object_or_404(MonitoringSession, pk=pk)
    try:
        body = json.loads(request.body or b"{}")
        taps = [round(float(t), 3) for t in body.get("tap_times", [])]
        rate = float(body.get("playback_rate", 1.0))
    except (ValueError, TypeError):
        return _err("Body must be JSON: {tap_times: [seconds...], playback_rate: number}")
    if len(taps) > 100000:
        return _err("Too many taps.")
    s.human_tap_times = sorted(taps)
    s.human_count = len(taps)
    s.human_playback_rate = rate
    s.save(update_fields=["human_tap_times", "human_count", "human_playback_rate"])
    return JsonResponse(session_json(s)["human"])


@require_GET
def session_csv(request, pk, kind):
    s = get_object_or_404(MonitoringSession, pk=pk)
    resp = HttpResponse(content_type="text/csv")
    resp["Content-Disposition"] = f'attachment; filename="session_{s.pk}_{kind}.csv"'
    w = csv.writer(resp)
    if kind == "events":
        w.writerow(["event_id", "timestamp_seconds", "frame", "track_id"])
        for e in s.drop_events.all():
            w.writerow([e.event_number, e.event_timestamp, e.frame, e.track_id])
    elif kind == "measurements":
        w.writerow(["timestamp_seconds", "total_drops", "drops_per_minute", "estimated_ml_per_hour",
                    "relative_liquid_height", "quality_status", "visibility_score"])
        for m in s.measurements.all():
            w.writerow([m.timestamp_seconds, m.total_drops, m.drops_per_minute, m.estimated_ml_per_hour,
                        m.relative_liquid_height, m.quality_status, m.visibility_score])
    elif kind == "alerts":
        w.writerow(["alert_type", "start_s", "end_s", "message", "acknowledged"])
        for a in s.alerts.all():
            w.writerow([a.alert_type, a.start_seconds, a.end_seconds, a.message, a.acknowledged])
    else:
        raise Http404
    return resp


# Range-aware video serving (lets the browser <video> seek; Django's static serve doesn't) ---

_RANGE_RE = re.compile(r"bytes=(\d*)-(\d*)")


@require_GET
def session_video(request, pk, which):
    s = get_object_or_404(MonitoringSession, pk=pk)
    if which == "annotated":
        if not s.annotated_video:
            raise Http404
        path = Path(settings.MEDIA_ROOT) / s.annotated_video
    elif which == "original":
        path = Path(s.uploaded_video.path)
    else:
        raise Http404
    if not path.exists():
        raise Http404
    return ranged_file_response(request, path)


def ranged_file_response(request, path: Path):
    size = path.stat().st_size
    ctype = mimetypes.guess_type(str(path))[0] or "application/octet-stream"
    m = _RANGE_RE.match(request.headers.get("Range", ""))
    if not m:
        resp = FileResponse(open(path, "rb"), content_type=ctype)
        resp["Accept-Ranges"] = "bytes"
        return resp
    start = int(m.group(1)) if m.group(1) else 0
    end = int(m.group(2)) if m.group(2) else size - 1
    if not m.group(1) and m.group(2):  # suffix range: last N bytes
        start, end = max(0, size - int(m.group(2))), size - 1
    end = min(end, size - 1)
    if start > end or start >= size:
        resp = HttpResponse(status=416)
        resp["Content-Range"] = f"bytes */{size}"
        return resp
    length = end - start + 1

    def chunks():
        with open(path, "rb") as f:
            f.seek(start)
            remaining = length
            while remaining > 0:
                data = f.read(min(65536, remaining))
                if not data:
                    break
                remaining -= len(data)
                yield data

    resp = StreamingHttpResponse(chunks(), status=206, content_type=ctype)
    resp["Content-Range"] = f"bytes {start}-{end}/{size}"
    resp["Content-Length"] = str(length)
    resp["Accept-Ranges"] = "bytes"
    return resp
