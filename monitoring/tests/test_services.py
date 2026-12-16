"""Unit tests for the pure-logic analysis services (no YOLO / video needed)."""

import json
from pathlib import Path

from django.test import SimpleTestCase

from monitoring.services import anomaly_detector as ad
from monitoring.services import drip_rate, infusion_rate, liquid_level, visibility
from monitoring.services.drop_counter import CounterConfig, DropCounter

CHAMBER = (400, 500, 650, 1200)  # x0, y0, x1, y1 -> height 700
H = 700


def px(y_norm):
    return CHAMBER[1] + y_norm * H


def falling_track(counter, track_id, start_frame, start_y=0.365, steps=(0.002, 0.003, 0.004, 0.008, 0.015, 0.03)):
    y = start_y
    counter.update(start_frame, CHAMBER, [(track_id, 525, px(y))])
    for i, dy in enumerate(steps, start=1):
        y += dy
        counter.update(start_frame + i, CHAMBER, [(track_id, 525, px(y))])


class DropCounterTests(SimpleTestCase):
    def test_single_falling_drop_counted_once(self):
        c = DropCounter(60)
        falling_track(c, 1, 0)
        # Keep feeding the same track lower down: it must not be counted again
        for f in range(7, 12):
            c.update(f, CHAMBER, [(1, 525, px(0.5 + f * 0.01))])
        self.assertEqual(c.total, 1)
        self.assertEqual(c.events[0].track_id, 1)

    def test_static_jittering_track_never_counted(self):
        c = DropCounter(60)
        jitter = [0.0, 0.006, -0.004, 0.007, -0.006, 0.005, -0.003, 0.006, -0.007, 0.004] * 20
        for f, j in enumerate(jitter):
            c.update(f, CHAMBER, [(4, 525, px(0.43 + j))])
        self.assertEqual(c.total, 0)

    def test_reassociation_jump_after_gap_is_rejected(self):
        c = DropCounter(60)
        c.update(0, CHAMBER, [(7, 525, px(0.365))])
        c.update(1, CHAMBER, [(7, 525, px(0.366))])
        # Track lost, then the ID reappears 17 frames later much lower (ByteTrack buffer)
        c.update(18, CHAMBER, [(7, 525, px(0.55))])
        c.update(19, CHAMBER, [(7, 525, px(0.60))])
        c.update(20, CHAMBER, [(7, 525, px(0.65))])
        c.update(21, CHAMBER, [(7, 525, px(0.70))])
        self.assertEqual(c.total, 0)
        self.assertEqual(c.rejected_jumps, 1)

    def test_drop_cut_off_by_end_of_clip_not_counted(self):
        c = DropCounter(60)
        falling_track(c, 3, 0, steps=(0.002, 0.003))  # still forming
        self.assertEqual(c.total, 0)

    def test_duplicate_detections_of_one_drop_are_merged(self):
        c = DropCounter(60)
        for f in range(7):
            y = 0.365 + [0, 0.002, 0.005, 0.009, 0.017, 0.032, 0.06][f]
            c.update(f, CHAMBER, [(1, 520, px(y)), (2, 530, px(y + 0.002))])
        self.assertEqual(c.total, 1)
        self.assertEqual(c.merged_duplicates, 1)

    def test_no_chamber_means_no_counting(self):
        c = DropCounter(60)
        for f in range(10):
            c.update(f, None, [(1, 525, 800 + f * 20)])
        self.assertEqual(c.total, 0)

    def test_camera_shake_is_cancelled_by_chamber_normalisation(self):
        """A static drop that moves with the camera (chamber moves too) is not counted."""
        c = DropCounter(60)
        for f in range(40):
            shift = (f % 10) * 4  # chamber and drop move down together
            box = (CHAMBER[0], CHAMBER[1] + shift, CHAMBER[2], CHAMBER[3] + shift)
            c.update(f, box, [(9, 525, px(0.43) + shift)])
        self.assertEqual(c.total, 0)

    def test_regular_stream_timestamps(self):
        c = DropCounter(60)
        for k in range(5):
            falling_track(c, 10 + k, k * 16)
        self.assertEqual(c.total, 5)
        iv = drip_rate.intervals([e.timestamp for e in c.events])
        for x in iv:
            self.assertAlmostEqual(x, 16 / 60, places=3)

    def test_invalid_fps(self):
        with self.assertRaises(ValueError):
            DropCounter(0)

    def test_phase1_recorded_detections_regression(self):
        """Regression on the saved Phase 1 ByteTrack output of droplets.mp4 (evidence 02)."""
        path = Path(__file__).resolve().parents[2] / "docs/evidence/raw/phase1_tracks_droplets.json"
        if not path.exists():
            self.skipTest("evidence file missing")
        frames = json.loads(path.read_text())
        c = DropCounter(60.0)
        for i, f in enumerate(frames):
            ch = [x for x in f if x[0] == 1]
            box = max(ch, key=lambda x: x[1])[3:] if ch else None
            c.update(i, box, [(x[2], (x[3] + x[5]) / 2, (x[4] + x[6]) / 2) for x in f if x[0] == 3])
        self.assertEqual(c.total, 12)


class DripRateTests(SimpleTestCase):
    def test_plan_examples(self):
        self.assertEqual(drip_rate.count_rate_dpm(32, 60), 32)
        self.assertEqual(drip_rate.count_rate_dpm(16, 30), 32)
        self.assertEqual(drip_rate.intervals([0.0, 1.8, 3.6, 5.4]), [1.8, 1.8, 1.8000000000000003])

    def test_interval_rate_needs_three_intervals(self):
        self.assertIsNone(drip_rate.interval_rate_dpm([0, 1, 2]))
        self.assertAlmostEqual(drip_rate.interval_rate_dpm([0, 1.875, 3.75, 5.625]), 32, places=5)

    def test_interval_rate_robust_to_one_missed_drop(self):
        ts = [0, 2, 4, 8, 10, 12]  # one missed drop at 6 s
        self.assertAlmostEqual(drip_rate.interval_rate_dpm(ts), 30)

    def test_zero_elapsed(self):
        self.assertIsNone(drip_rate.count_rate_dpm(5, 0))

    def test_summary(self):
        s = drip_rate.summarise([0.5, 1.5, 2.5, 3.5, 4.5], 5.0)
        self.assertEqual(s["total_drops"], 5)
        self.assertEqual(s["interval_rate_dpm"], 60.0)
        self.assertEqual(s["count_rate_dpm"], 60.0)
        self.assertEqual(s["interval_cv"], 0.0)
        self.assertTrue(s["rolling"])


class InfusionRateTests(SimpleTestCase):
    def test_plan_example(self):
        self.assertEqual(infusion_rate.estimated_ml_per_hour(32, 20), 96.0)

    def test_no_drop_factor_no_estimate(self):
        self.assertIsNone(infusion_rate.estimated_ml_per_hour(32, None))
        self.assertIsNone(infusion_rate.estimated_ml_per_hour(None, 20))

    def test_validate_drop_factor(self):
        self.assertEqual(infusion_rate.validate_drop_factor("20"), 20.0)
        for bad in ("", None, "abc", "-5", "0", "500"):
            self.assertIsNone(infusion_rate.validate_drop_factor(bad))


class LiquidLevelTests(SimpleTestCase):
    def test_plan_example(self):
        # chamber 200 px tall, liquid 40 px -> 0.20
        self.assertAlmostEqual(liquid_level.relative_height((0, 100, 50, 300), 260), 0.20)

    def test_missing_or_implausible(self):
        self.assertIsNone(liquid_level.relative_height(None, 10))
        self.assertIsNone(liquid_level.relative_height((0, 100, 50, 300), None))
        self.assertIsNone(liquid_level.relative_height((0, 100, 50, 300), 0))

    def test_rolling_median_removes_spike(self):
        vals = [0.3] * 7 + [0.9] + [0.3] * 7
        self.assertEqual(liquid_level.rolling_median(vals, 5)[7], 0.3)

    def test_summary_abstains_on_low_coverage(self):
        s = liquid_level.summarise([None] * 8 + [0.3, 0.3])
        self.assertFalse(s["measurable"])


class VisibilityTests(SimpleTestCase):
    def test_scores(self):
        self.assertEqual(visibility.frame_score([]), 0.0)
        self.assertEqual(visibility.frame_score([0.9]), 0.9)
        # two similar chamber candidates => ambiguous => penalised
        self.assertEqual(visibility.frame_score([0.49, 0.37]), 0.245)
        self.assertEqual(visibility.frame_status(0.9), visibility.GOOD)
        self.assertEqual(visibility.frame_status(0.3), visibility.POOR)


class AnomalyTests(SimpleTestCase):
    fps = 10

    def run_eval(self, ts, duration, statuses=None, target=None, tol=10):
        statuses = statuses or [visibility.GOOD] * int(duration * self.fps)
        rolling = drip_rate.rolling_rate_series(ts, duration)
        return ad.evaluate(ts, statuses, self.fps, duration, target, tol, rolling)

    def test_bounds(self):
        lo, hi = ad.target_bounds(32, 10)
        self.assertAlmostEqual(lo, 28.8)
        self.assertAlmostEqual(hi, 35.2)

    def test_normal(self):
        ts = [i * 1.875 for i in range(17)]  # 32 dpm for 30 s
        r = self.run_eval(ts, 30, target=32)
        self.assertEqual(r["observation"], ad.WITHIN)
        self.assertFalse(r["alerts"])

    def test_slow(self):
        ts = [i * 3.0 for i in range(10)]  # 20 dpm
        r = self.run_eval(ts, 30, target=32)
        self.assertEqual(r["observation"], ad.BELOW)

    def test_fast(self):
        ts = [i * 1.0 for i in range(30)]  # 60 dpm
        r = self.run_eval(ts, 30, target=32)
        self.assertEqual(r["observation"], ad.ABOVE)
        self.assertTrue(any(a["alert_type"] == ad.A_ABOVE for a in r["alerts"]))

    def test_irregular(self):
        ts, t = [], 0.0
        for gap in [0.5, 3.0, 0.6, 2.8, 0.4, 3.2, 0.5, 2.9]:
            t += gap
            ts.append(t)
        r = self.run_eval(ts, 15)
        self.assertEqual(r["observation"], ad.IRREGULAR)

    def test_no_flow_with_good_visibility(self):
        r = self.run_eval([0.5, 1.5], 20)
        self.assertTrue(any(a["alert_type"] == ad.A_NO_FLOW for a in r["alerts"]))

    def test_missed_detections_with_poor_visibility_are_not_no_flow(self):
        """The key safety property: a gap during poor visibility is never reported as no-flow."""
        duration = 20
        statuses = [visibility.GOOD] * 20 + [visibility.POOR] * 60 + [visibility.GOOD] * 120
        ts = [0.2, 0.7, 1.2, 1.7, 15.5, 16.0, 16.5, 17.0]
        r = self.run_eval(ts, duration, statuses=statuses)
        types = {a["alert_type"] for a in r["alerts"]}
        self.assertNotIn(ad.A_NO_FLOW, types)
        self.assertIn(ad.A_GAP_UNVERIFIED, types)
        self.assertIn(ad.A_LOW_VIS, types)

    def test_clip_with_insufficient_visibility_abstains(self):
        statuses = [visibility.POOR] * 150 + [visibility.GOOD] * 50
        r = self.run_eval([1, 2, 3, 4, 5], 20, statuses=statuses, target=32)
        self.assertEqual(r["observation"], ad.LOW_VIS)
        self.assertIsNone(r["rate_dpm"])

    def test_no_target(self):
        ts = [i * 2.0 for i in range(6)]
        r = self.run_eval(ts, 12)
        self.assertEqual(r["observation"], ad.NO_TARGET)


class ClipLevelAlertTests(SimpleTestCase):
    def test_borderline_out_of_range_still_raises_alert(self):
        """Banner and alert list must agree even when no rolling window stays out of range for 1 s."""
        ts = [i * 0.2667 for i in range(13)]          # ~225 dpm over 3.2 s
        statuses = [visibility.GOOD] * 34
        rolling = [{"t": 0.25, "dpm": None}, {"t": 2.0, "dpm": 225.0}, {"t": 2.5, "dpm": 218.0}]
        r = ad.evaluate(ts, statuses, 10, 3.4, 200, 10, rolling)
        self.assertEqual(r["observation"], ad.ABOVE)
        above = [a for a in r["alerts"] if a["alert_type"] == ad.A_ABOVE]
        self.assertEqual(len(above), 1)
        self.assertEqual(above[0]["evidence"]["scope"], "clip")
