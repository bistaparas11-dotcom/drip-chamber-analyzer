"""API and persistence tests (the YOLO pipeline is mocked: those runs are evidenced separately)."""

import json
import shutil
import tempfile
from pathlib import Path
from unittest import mock

import cv2
import numpy as np
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings

from monitoring import worker
from monitoring.models import MonitoringSession

TMP_MEDIA = tempfile.mkdtemp(prefix="drip_test_media_")


def tiny_video_bytes(frames=10, fps=10):
    path = Path(tempfile.mkdtemp()) / "tiny.mp4"
    w = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), fps, (64, 96))
    for i in range(frames):
        w.write(np.full((96, 64, 3), i * 20 % 255, dtype=np.uint8))
    w.release()
    return path.read_bytes()


def fake_result(media_root: Path, session_id: int) -> dict:
    out = media_root / "processed" / f"session_{session_id}"
    out.mkdir(parents=True, exist_ok=True)
    (out / "annotated.mp4").write_bytes(b"0123456789" * 100)
    events = [{"event_id": i + 1, "frame": 10 + i * 16, "timestamp_seconds": (10 + i * 16) / 60,
               "track_id": 100 + i, "y_norm": 0.4} for i in range(5)]
    return {
        "events": events,
        "rate": {"total_drops": 5, "duration_s": 1.5, "count_rate_dpm": 200.0, "interval_rate_dpm": 225.0,
                 "mean_interval_s": 0.2667, "median_interval_s": 0.2667, "min_rate_dpm": 225.0,
                 "max_rate_dpm": 225.0, "interval_cv": 0.0, "intervals_s": [0.2667] * 4,
                 "rolling": [{"t": 0.25, "dpm": None}, {"t": 0.5, "dpm": None}, {"t": 1.0, "dpm": 225.0}]},
        "flow": {"observation": "measured_no_target", "label": "x", "visible_fraction": 1.0, "rate_dpm": 225.0,
                 "bounds": None, "alerts": [{"alert_type": "irregular_timing", "start_s": 0.1, "end_s": 1.0,
                                             "message": "m", "evidence": {}}]},
        "infusion": {"drop_factor": 20.0, "estimated_ml_per_hour": 675.0},
        "liquid": {"measurable": True, "coverage": 1.0, "median": 0.28, "min": 0.27, "max": 0.29},
        "visibility": {"visible_fraction": 1.0, "mean_score": 0.9},
        "counter_diagnostics": {"merged_duplicates": 0, "rejected_reassociation_jumps": 0, "config": {}},
        "video": {"fps": 60.0, "frame_count": 90, "width": 64, "height": 96, "duration_s": 1.5,
                  "frames_processed": 90},
        "per_frame": [{"t": i / 60, "vis": 0.9, "liquid": 0.28, "n_drop_dets": 1} for i in range(90)],
        "annotated_path": str(out / "annotated.mp4"),
    }


@override_settings(MEDIA_ROOT=TMP_MEDIA)
class ApiTests(TestCase):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(TMP_MEDIA, ignore_errors=True)

    def upload(self, name="clip.mp4", content=None, **fields):
        content = content if content is not None else tiny_video_bytes()
        data = {"video": SimpleUploadedFile(name, content, content_type="video/mp4"), **fields}
        with mock.patch("monitoring.worker.start_processing") as start:
            resp = self.client.post("/api/sessions/", data)
        return resp, start

    def test_upload_creates_session_and_starts_processing(self):
        resp, start = self.upload(drop_factor="20", target_dpm="32", tolerance_pct="10")
        self.assertEqual(resp.status_code, 201, resp.content)
        body = resp.json()
        self.assertEqual(body["config"]["drop_factor"], 20.0)
        start.assert_called_once_with(body["id"])

    def test_rejects_wrong_extension(self):
        resp, start = self.upload(name="notes.txt", content=b"hello")
        self.assertEqual(resp.status_code, 400)
        start.assert_not_called()

    def test_rejects_unreadable_video(self):
        resp, _ = self.upload(name="broken.mp4", content=b"not a video")
        self.assertEqual(resp.status_code, 400)
        self.assertIn("could not be read", resp.json()["error"])
        self.assertEqual(MonitoringSession.objects.count(), 0)

    def test_rejects_bad_drop_factor(self):
        resp, _ = self.upload(drop_factor="0")
        self.assertEqual(resp.status_code, 400)

    def test_missing_file(self):
        resp = self.client.post("/api/sessions/", {})
        self.assertEqual(resp.status_code, 400)

    def test_results_not_ready(self):
        resp, _ = self.upload()
        sid = resp.json()["id"]
        self.assertEqual(self.client.get(f"/api/sessions/{sid}/results/").status_code, 409)

    def test_full_flow_with_saved_results(self):
        resp, _ = self.upload(drop_factor="20")
        sid = resp.json()["id"]
        s = MonitoringSession.objects.get(pk=sid)
        worker.save_results(s, fake_result(Path(TMP_MEDIA), sid))

        r = self.client.get(f"/api/sessions/{sid}/results/").json()
        self.assertEqual(r["summary"]["rate"]["total_drops"], 5)
        self.assertNotIn("rolling", r["summary"]["rate"])
        self.assertEqual(len(r["measurements"]), 3)
        self.assertEqual(r["measurements"][-1]["estimated_ml_per_hour"], 675.0)

        ev = self.client.get(f"/api/sessions/{sid}/events/").json()
        self.assertEqual(ev["total_drops"], 5)

        alerts = self.client.get(f"/api/sessions/{sid}/alerts/").json()["alerts"]
        ack = self.client.post(f"/api/sessions/{sid}/alerts/{alerts[0]['id']}/ack/")
        self.assertTrue(ack.json()["acknowledged"])

        csv = self.client.get(f"/api/sessions/{sid}/csv/events/")
        self.assertEqual(csv.content.decode().strip().count("\n"), 5)

        hc = self.client.post(f"/api/sessions/{sid}/human-count/", data=json.dumps(
            {"tap_times": [0.2, 0.45, 0.7, 0.98], "playback_rate": 0.25}), content_type="application/json")
        self.assertEqual(hc.json()["count"], 4)
        self.assertEqual(hc.json()["abs_error"], 1)

        self.assertEqual(self.client.get(f"/sessions/{sid}/report/").status_code, 200)
        self.assertEqual(self.client.get(f"/sessions/{sid}/").status_code, 200)

    def test_video_range_request(self):
        resp, _ = self.upload()
        sid = resp.json()["id"]
        worker.save_results(MonitoringSession.objects.get(pk=sid), fake_result(Path(TMP_MEDIA), sid))
        r = self.client.get(f"/api/sessions/{sid}/video/annotated/", HTTP_RANGE="bytes=10-19")
        self.assertEqual(r.status_code, 206)
        self.assertEqual(b"".join(r.streaming_content), b"0123456789")
        self.assertEqual(r["Content-Range"], "bytes 10-19/1000")

    def test_upload_page(self):
        self.assertEqual(self.client.get("/").status_code, 200)
