"""CLI pipeline: python manage.py analyze_video media/inp/droplets.mp4 --drop-factor 20 --target 200

Runs the full AI pipeline without the web UI or the database. Useful for evaluation runs.
"""

import json
import time
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand

from monitoring.services.video_processor import AnalysisConfig, process_video


class Command(BaseCommand):
    help = "Analyse an IV drip-chamber video and write annotated.mp4, detections.json and analysis.json"

    def add_arguments(self, parser):
        parser.add_argument("video")
        parser.add_argument("--out", default=None, help="output folder (default media/cli/<video stem>)")
        parser.add_argument("--drop-factor", type=float, default=None)
        parser.add_argument("--target", type=float, default=None, help="target drops/min")
        parser.add_argument("--tolerance", type=float, default=10.0, help="tolerance percent")
        parser.add_argument("--no-flow-s", type=float, default=5.0)

    def handle(self, *args, **opts):
        video = Path(opts["video"])
        out = Path(opts["out"] or settings.MEDIA_ROOT / "cli" / video.stem)
        cfg = AnalysisConfig(drop_factor=opts["drop_factor"], target_dpm=opts["target"],
                             tolerance_pct=opts["tolerance"], no_flow_s=opts["no_flow_s"],
                             detection_conf=settings.DRIP_DETECTION_CONF)
        start = time.time()
        last = [-1]

        def progress(frac, stage):
            pct = int(frac * 100)
            if pct // 10 != last[0] // 10:
                self.stdout.write(f"  {pct:3d}% {stage}")
            last[0] = pct

        result = process_video(video, out, settings.DRIP_MODEL_PATH, settings.DRIP_TRACKER_CONFIG,
                               cfg, progress)
        summary = {k: result[k] for k in ("video", "flow", "infusion", "liquid", "visibility",
                                          "counter_diagnostics")}
        summary["rate"] = {k: v for k, v in result["rate"].items() if k != "rolling"}
        summary["event_frames"] = [e["frame"] for e in result["events"]]
        summary["processing_s"] = round(time.time() - start, 1)
        (out / "summary.json").write_text(json.dumps(summary, indent=1), encoding="utf-8")
        self.stdout.write(json.dumps(summary, indent=1))
        self.stdout.write(self.style.SUCCESS(f"Wrote {out}"))
