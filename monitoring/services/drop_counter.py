"""Motion-based drop counter.

Why not a fixed counting line? Phase 1 tracking (docs/evidence/01) showed long-lived,
*static* droplet tracks: a hanging drop at the drip tip and reflections. They sit in the
same vertical band where a line would go and jitter with the hand-held camera, so they
would cross the line again and again. ByteTrack also re-attaches a lost ID far below
the chamber ~17 frames later.

So a physical drop is counted **once per track** when that track shows *sustained
downward motion relative to the chamber*:

* y is normalised to the chamber box (0 = top, 1 = bottom). This cancels camera shake.
* Within a sliding time window, the track must descend by at least ``min_descent``
  and take at least ``min_down_steps`` downward steps.
* An observation that arrives after a gap of more than ``max_gap_frames`` is a
  re-association jump, so the track is retired and never counted from it.
* Two events closer than ``refractory_s`` are merged (duplicate detections of one drop).

The module is pure Python (no torch / OpenCV) so it can be unit tested and re-run
offline on saved detections.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field


@dataclass(frozen=True)
class CounterConfig:
    min_descent: float = 0.022      # fraction of chamber height (centre of the stable 0.02-0.025 plateau, evidence 02)
    window_s: float = 0.25          # seconds over which the descent must happen
    min_down_steps: int = 3         # frames with dy > 0 inside the window
    max_gap_frames: int = 3         # longer gap => re-association jump => retire track
    refractory_s: float = 0.08      # merge events closer than this


@dataclass
class DropEvent:
    event_id: int
    frame: int
    timestamp: float
    track_id: int
    y_norm: float

    def as_dict(self) -> dict:
        return {
            "event_id": self.event_id,
            "frame": self.frame,
            "timestamp_seconds": round(self.timestamp, 4),
            "track_id": self.track_id,
            "y_norm": round(self.y_norm, 4),
        }


@dataclass
class _TrackState:
    history: deque = field(default_factory=deque)  # (timestamp, y_norm)
    last_frame: int = -1
    counted: bool = False
    retired: bool = False


def normalise_y(cy: float, chamber_box: tuple[float, float, float, float]) -> float | None:
    """Map an image y coordinate into chamber coordinates (0 top, 1 bottom)."""
    _, y0, _, y1 = chamber_box
    height = y1 - y0
    if height <= 1:
        return None
    return (cy - y0) / height


def inside_roi(cx: float, cy: float, chamber_box, margin: float = 0.05) -> bool:
    """Is a point inside the chamber box (with a small relative margin)?"""
    x0, y0, x1, y1 = chamber_box
    mx, my = (x1 - x0) * margin, (y1 - y0) * margin
    return (x0 - mx) <= cx <= (x1 + mx) and (y0 - my) <= cy <= (y1 + my)


class DropCounter:
    """Feed one frame at a time with :meth:`update`. It returns newly confirmed events."""

    def __init__(self, fps: float, config: CounterConfig | None = None):
        if fps <= 0:
            raise ValueError("fps must be positive")
        self.fps = fps
        self.config = config or CounterConfig()
        self.events: list[DropEvent] = []
        self.merged_duplicates = 0
        self.rejected_jumps = 0
        self._tracks: dict[int, _TrackState] = {}

    def update(self, frame_idx: int, chamber_box, droplets) -> list[DropEvent]:
        """Process one frame.

        ``chamber_box`` is ``(x0, y0, x1, y1)`` or ``None`` if the chamber is not visible.
        ``droplets`` is an iterable of ``(track_id, cx, cy)`` in image pixels.
        Without a chamber, drops cannot be placed reliably, so nothing is counted.
        """
        if chamber_box is None:
            return []
        t = frame_idx / self.fps
        new_events: list[DropEvent] = []
        cfg = self.config

        for track_id, cx, cy in droplets:
            if track_id is None or not inside_roi(cx, cy, chamber_box):
                continue
            y = normalise_y(cy, chamber_box)
            if y is None:
                continue
            state = self._tracks.setdefault(int(track_id), _TrackState())
            if state.counted or state.retired:
                continue
            if state.last_frame >= 0 and frame_idx - state.last_frame > cfg.max_gap_frames:
                state.retired = True
                self.rejected_jumps += 1
                continue
            state.last_frame = frame_idx
            state.history.append((t, y))
            while state.history and t - state.history[0][0] > cfg.window_s:
                state.history.popleft()

            if self._is_falling(state.history):
                state.counted = True
                if self.events and t - self.events[-1].timestamp < cfg.refractory_s:
                    self.merged_duplicates += 1
                    continue
                event = DropEvent(len(self.events) + 1, frame_idx, t, int(track_id), y)
                self.events.append(event)
                new_events.append(event)
        return new_events

    def _is_falling(self, history) -> bool:
        if len(history) < self.config.min_down_steps + 1:
            return False
        ys = [y for _, y in history]
        down_steps = sum(1 for a, b in zip(ys, ys[1:]) if b > a)
        return ys[-1] - min(ys) >= self.config.min_descent and down_steps >= self.config.min_down_steps

    @property
    def total(self) -> int:
        return len(self.events)
