"""Estimated infusion rate (reference plan §3.4).

estimated_ml_per_hour = (D * 60) / F
  D = measured drops per minute, F = infusion-set drop factor (drops per mL).

The drop factor is never assumed. It must come from the actual infusion set's
specification, entered by the user. Without it, no mL/hour is produced.
"""

from __future__ import annotations

COMMON_DROP_FACTORS = (10, 15, 20, 60)


def validate_drop_factor(value) -> float | None:
    """Return a positive drop factor or None if missing/invalid."""
    if value in (None, ""):
        return None
    try:
        f = float(value)
    except (TypeError, ValueError):
        return None
    return f if 0 < f <= 100 else None


def estimated_ml_per_hour(drops_per_minute: float | None, drop_factor: float | None) -> float | None:
    if drops_per_minute is None or drop_factor is None or drop_factor <= 0:
        return None
    return round(drops_per_minute * 60.0 / drop_factor, 2)
