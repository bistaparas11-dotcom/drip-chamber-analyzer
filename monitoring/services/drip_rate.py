"""Drip-rate measurements from confirmed drop-event timestamps (reference plan §3.1-3.3).

All functions take plain lists of timestamps in seconds, so results can be audited
and recalculated from the stored events.
"""

from __future__ import annotations

import statistics

MIN_INTERVALS_FOR_RATE = 3


def intervals(timestamps: list[float]) -> list[float]:
    """interval_i = t_i - t_(i-1)"""
    ts = sorted(timestamps)
    return [b - a for a, b in zip(ts, ts[1:])]


def count_rate_dpm(n_drops: int, elapsed_s: float) -> float | None:
    """drip_rate_dpm = counted_drops / elapsed_minutes"""
    if elapsed_s <= 0:
        return None
    return n_drops / (elapsed_s / 60.0)


def interval_rate_dpm(timestamps: list[float]) -> float | None:
    """Rate from the median inter-drop interval: 60 / median(interval).

    Short clips (3-7 s) make count/elapsed very sensitive to where the clip starts
    and ends. The median interval is robust to one missed or duplicated event.
    Needs at least MIN_INTERVALS_FOR_RATE intervals; otherwise returns None (abstain).
    """
    iv = intervals(timestamps)
    if len(iv) < MIN_INTERVALS_FOR_RATE:
        return None
    med = statistics.median(iv)
    return 60.0 / med if med > 0 else None


def coefficient_of_variation(values: list[float]) -> float | None:
    if len(values) < 2:
        return None
    mean = statistics.fmean(values)
    return statistics.stdev(values) / mean if mean > 0 else None


def rolling_rate_series(timestamps: list[float], duration_s: float, n_events: int = 5,
                        step_s: float = 0.25, max_age_s: float = 10.0) -> list[dict]:
    """Rolling interval-based rate sampled every ``step_s`` seconds.

    At each sample time t, the rate comes from the last ``n_events`` events at or
    before t. This window adapts to both slow (30 dpm) and fast (200+ dpm) drips.
    If the newest event is older than ``max_age_s``, the rate is None.
    """
    ts = sorted(timestamps)
    series = []
    t = step_s
    while t <= duration_s + 1e-9:
        past = [x for x in ts if x <= t]
        recent = past[-n_events:]
        rate = interval_rate_dpm(recent) if recent and t - recent[-1] <= max_age_s else None
        series.append({"t": round(t, 3), "dpm": round(rate, 2) if rate else None})
        t += step_s
    return series


def summarise(timestamps: list[float], duration_s: float) -> dict:
    ts = sorted(timestamps)
    iv = intervals(ts)
    rates = [60.0 / x for x in iv if x > 0]
    return {
        "total_drops": len(ts),
        "duration_s": round(duration_s, 3),
        "count_rate_dpm": _r(count_rate_dpm(len(ts), duration_s)),
        "interval_rate_dpm": _r(interval_rate_dpm(ts)),
        "mean_interval_s": _r(statistics.fmean(iv), 4) if iv else None,
        "median_interval_s": _r(statistics.median(iv), 4) if iv else None,
        "min_rate_dpm": _r(min(rates)) if rates else None,
        "max_rate_dpm": _r(max(rates)) if rates else None,
        "interval_cv": _r(coefficient_of_variation(iv), 3) if iv else None,
        "intervals_s": [round(x, 4) for x in iv],
        "rolling": rolling_rate_series(ts, duration_s),
    }


def _r(x, nd: int = 2):
    return None if x is None else round(x, nd)
