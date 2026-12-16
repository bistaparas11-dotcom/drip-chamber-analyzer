"""Relative liquid height inside the drip chamber (reference plan §2.4, §3.5).

relative_liquid_height = (chamber_bottom - liquid_top) / chamber_height

This is a *relative image measurement*. It is not a volume, and it says nothing about
the fluid left in the IV bag. The liquid top comes from the segmentation mask
when available (more precise than the box). Frame values are smoothed with a rolling
median because the box/mask top jitters with the hand-held camera.
"""

from __future__ import annotations

import statistics


def relative_height(chamber_box, liquid_top_y: float | None) -> float | None:
    if chamber_box is None or liquid_top_y is None:
        return None
    _, y0, _, y1 = chamber_box
    h = y1 - y0
    if h <= 1:
        return None
    value = (y1 - liquid_top_y) / h
    if value < -0.05 or value > 1.05:   # implausible: liquid outside chamber
        return None
    return min(max(value, 0.0), 1.0)


def rolling_median(values: list[float | None], window: int = 15) -> list[float | None]:
    """Centred rolling median that ignores None. Frames with no measurement stay None."""
    out: list[float | None] = []
    half = window // 2
    for i, v in enumerate(values):
        if v is None:
            out.append(None)
            continue
        win = [x for x in values[max(0, i - half): i + half + 1] if x is not None]
        out.append(statistics.median(win))
    return out


def summarise(per_frame: list[float | None], min_coverage: float = 0.5) -> dict:
    """Summary over the clip. Abstains if the level is measurable in < min_coverage of frames."""
    n = len(per_frame)
    measured = [v for v in per_frame if v is not None]
    coverage = len(measured) / n if n else 0.0
    if not measured or coverage < min_coverage:
        return {"measurable": False, "coverage": round(coverage, 3), "median": None,
                "min": None, "max": None}
    return {
        "measurable": True,
        "coverage": round(coverage, 3),
        "median": round(statistics.median(measured), 3),
        "min": round(min(measured), 3),
        "max": round(max(measured), 3),
    }
