"""Per-frame visibility score: how well can the AI see the drip chamber?

This is the honest-machine-eye gate. Every measurement and every flow observation
is conditioned on it. When visibility is poor, the app abstains ("insufficient
visual confidence") instead of producing numbers or a false no-flow alarm.
"""

from __future__ import annotations

from dataclasses import dataclass

GOOD = "good"
POOR = "poor"


@dataclass(frozen=True)
class VisibilityConfig:
    chamber_conf_good: float = 0.60     # chamber detection confidence considered reliable
    ambiguous_ratio: float = 0.75       # 2nd chamber conf / best conf above this => ambiguous
    window_frames_s: float = 1.0        # rolling window for the visible fraction
    min_visible_fraction: float = 0.70  # fraction of good frames needed to trust a window
    clip_min_visible_fraction: float = 0.60


def frame_score(chamber_confs: list[float], cfg: VisibilityConfig = VisibilityConfig()) -> float:
    """0..1 score for one frame.

    Uses the best chamber confidence, penalised when a second, similarly confident
    chamber candidate exists (the model is unsure *which* object is the chamber).
    """
    if not chamber_confs:
        return 0.0
    confs = sorted(chamber_confs, reverse=True)
    score = confs[0]
    if len(confs) > 1 and confs[1] / confs[0] >= cfg.ambiguous_ratio:
        score *= 0.5
    return round(score, 3)


def frame_status(score: float, cfg: VisibilityConfig = VisibilityConfig()) -> str:
    return GOOD if score >= cfg.chamber_conf_good else POOR


def visible_fraction(statuses: list[str]) -> float:
    return sum(1 for s in statuses if s == GOOD) / len(statuses) if statuses else 0.0
