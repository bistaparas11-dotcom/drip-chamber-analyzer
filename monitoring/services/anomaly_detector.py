"""Flow observations and alerts (reference plan §2.6, §3.6, Phase 4).

These are video-derived observations for a human to review, not diagnoses. The
central rule: a missed detection is not proof that flow stopped. Every rule is gated
by visibility. When the chamber is not clearly visible, the output is
"insufficient visual confidence", never "no flow".
"""

from __future__ import annotations

from dataclasses import dataclass

from . import drip_rate
from .visibility import GOOD, visible_fraction

# Overall flow observations
WITHIN = "within_range"
BELOW = "below_range"
ABOVE = "above_range"
NO_DROPS = "no_detected_drops"
IRREGULAR = "irregular"
LOW_VIS = "insufficient_visibility"
NO_TARGET = "measured_no_target"
TOO_SHORT = "insufficient_events"

# Alert types
A_LOW_VIS = "low_visibility"
A_NO_FLOW = "no_flow_observed"
A_GAP_UNVERIFIED = "gap_unverified"
A_BELOW = "below_target"
A_ABOVE = "above_target"
A_IRREGULAR = "irregular_timing"

LABELS = {
    WITHIN: "Within configured range",
    BELOW: "Below configured range",
    ABOVE: "Above configured range",
    NO_DROPS: "No confirmed drops while chamber visible",
    IRREGULAR: "Irregular drop timing",
    LOW_VIS: "Insufficient visual confidence: no measurement given",
    NO_TARGET: "Rate measured (no target configured)",
    TOO_SHORT: "Too few drops to estimate a rate",
}


@dataclass(frozen=True)
class AnomalyConfig:
    no_flow_s: float = 5.0            # gap without a confirmed drop before flagging
    confirm_s: float = 1.0            # out-of-range must persist this long
    irregular_cv: float = 0.35        # coefficient of variation of intervals
    min_intervals_irregular: int = 4
    min_low_vis_run_s: float = 0.5
    window_visible_fraction: float = 0.70
    clip_visible_fraction: float = 0.60


def target_bounds(target: float | None, tolerance_pct: float | None):
    """Lower/upper bounds: T*(1-p), T*(1+p)."""
    if not target or target <= 0:
        return None
    p = (tolerance_pct or 0) / 100.0
    return target * (1 - p), target * (1 + p)


def classify_rate(rate: float | None, bounds) -> str:
    if rate is None:
        return TOO_SHORT
    if bounds is None:
        return NO_TARGET
    lo, hi = bounds
    if rate < lo:
        return BELOW
    if rate > hi:
        return ABOVE
    return WITHIN


def _alert(kind, start, end, message, **evidence):
    return {"alert_type": kind, "start_s": round(start, 3), "end_s": round(end, 3),
            "message": message, "evidence": evidence}


def _frame_slice(statuses, fps, start_s, end_s):
    a = max(0, int(start_s * fps))
    b = min(len(statuses), int(end_s * fps) + 1)
    return statuses[a:b]


def low_visibility_runs(statuses: list[str], fps: float, min_run_s: float):
    runs, start = [], None
    for i, s in enumerate(statuses + [GOOD]):
        if s != GOOD and start is None:
            start = i
        elif s == GOOD and start is not None:
            if (i - start) / fps >= min_run_s:
                runs.append((start / fps, i / fps))
            start = None
    return runs


def evaluate(timestamps: list[float], statuses: list[str], fps: float, duration_s: float,
             target_dpm: float | None = None, tolerance_pct: float | None = None,
             rolling: list[dict] | None = None, cfg: AnomalyConfig = AnomalyConfig()) -> dict:
    """Return ``{"observation", "label", "alerts", "visible_fraction", "rate_dpm"}``."""
    ts = sorted(timestamps)
    alerts: list[dict] = []
    clip_vis = visible_fraction(statuses)

    for a, b in low_visibility_runs(statuses, fps, cfg.min_low_vis_run_s):
        alerts.append(_alert(A_LOW_VIS, a, b,
                             f"Chamber not clearly visible for {b - a:.1f} s: measurements paused.",
                             duration_s=round(b - a, 2)))

    if clip_vis < cfg.clip_visible_fraction:
        return {"observation": LOW_VIS, "label": LABELS[LOW_VIS], "alerts": alerts,
                "visible_fraction": round(clip_vis, 3), "rate_dpm": None}

    # Gaps without confirmed drops (including the clip start and end)
    edges = [0.0] + ts + [duration_s]
    for a, b in zip(edges, edges[1:]):
        if b - a < cfg.no_flow_s:
            continue
        gap_vis = visible_fraction(_frame_slice(statuses, fps, a, b))
        if gap_vis >= cfg.window_visible_fraction:
            alerts.append(_alert(A_NO_FLOW, a, b,
                                 f"No confirmed drop for {b - a:.1f} s while the chamber was clearly visible. Please check the infusion.",
                                 gap_s=round(b - a, 2), visible_fraction=round(gap_vis, 2)))
        else:
            alerts.append(_alert(A_GAP_UNVERIFIED, a, b,
                                 f"No drop seen for {b - a:.1f} s, but the chamber was not clearly visible, so the AI cannot tell whether flow stopped.",
                                 gap_s=round(b - a, 2), visible_fraction=round(gap_vis, 2)))

    bounds = target_bounds(target_dpm, tolerance_pct)
    if bounds and rolling:
        alerts.extend(_persistent_out_of_range(rolling, bounds, cfg.confirm_s))

    iv = drip_rate.intervals(ts)
    cv = drip_rate.coefficient_of_variation(iv)
    irregular = cv is not None and len(iv) >= cfg.min_intervals_irregular and cv > cfg.irregular_cv
    if irregular:
        alerts.append(_alert(A_IRREGULAR, ts[0], ts[-1],
                             f"Drop timing varies a lot (CV {cv:.2f}). Missed detections can also cause this.",
                             interval_cv=round(cv, 3)))

    rate = drip_rate.interval_rate_dpm(ts)
    if not ts:
        observation = NO_DROPS
    elif any(a["alert_type"] == A_NO_FLOW for a in alerts) and rate is None:
        observation = NO_DROPS
    else:
        observation = classify_rate(rate, bounds)
        wanted = {BELOW: A_BELOW, ABOVE: A_ABOVE}.get(observation)
        if wanted and not any(a["alert_type"] == wanted for a in alerts):
            # Clip-level result is out of range, but no rolling window stayed out long enough to
            # confirm. Still raise one alert so the banner and the alert list agree.
            lo, hi = bounds
            alerts.append(_alert(wanted, ts[0], ts[-1],
                                 f"Clip median rate {rate:.1f} drops/min is {'below' if wanted == A_BELOW else 'above'} "
                                 f"the configured range ({lo:.1f}-{hi:.1f}). Short-term rates did not stay out of "
                                 f"range for {cfg.confirm_s:.0f} s, so treat this as borderline.",
                                 clip_rate=round(rate, 2), low=round(lo, 2), high=round(hi, 2), scope="clip"))
        if irregular and observation in (WITHIN, NO_TARGET):
            observation = IRREGULAR

    alerts.sort(key=lambda a: a["start_s"])
    return {"observation": observation, "label": LABELS[observation], "alerts": alerts,
            "visible_fraction": round(clip_vis, 3),
            "rate_dpm": round(rate, 2) if rate else None,
            "bounds": [round(b, 2) for b in bounds] if bounds else None}


def _persistent_out_of_range(rolling, bounds, confirm_s):
    lo, hi = bounds
    alerts, run_kind, run_start, last_t = [], None, None, None

    def close(end_t):
        if run_kind and end_t - run_start >= confirm_s:
            kind = A_BELOW if run_kind == "below" else A_ABOVE
            alerts.append(_alert(kind, run_start, end_t,
                                 f"Rolling rate {run_kind} the configured range ({lo:.1f}-{hi:.1f} drops/min) for {end_t - run_start:.1f} s.",
                                 low=round(lo, 2), high=round(hi, 2)))

    for point in rolling:
        r, t = point["dpm"], point["t"]
        kind = None if r is None else ("below" if r < lo else "above" if r > hi else None)
        if kind != run_kind:
            close(last_t if last_t is not None else t)
            run_kind, run_start = kind, t
        last_t = t
    if last_t is not None:
        close(last_t)
    return alerts
