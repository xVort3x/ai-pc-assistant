"""One switch for every animation: durations collapse to zero under reduced motion.

Qt-free on purpose -- :mod:`anim` (pure timing maths) imports this, and the tests check it
as plain functions. Callers always go through the functions here (``motion.ms(...)``)
instead of importing ``ENABLED``, so a settings change reaches every animation at once.
"""
from __future__ import annotations

ENABLED = True

SCROLL_MIN_MS = 90
SCROLL_MAX_MS = 320
SCROLL_MS_PER_PX = 0.45


def set_enabled(on: bool) -> None:
    global ENABLED
    ENABLED = bool(on)


def ms(value: int) -> int:
    """`value` milliseconds, or 0 when motion is off."""
    return int(value) if ENABLED else 0


def _clamp(t: float) -> float:
    return 0.0 if t < 0.0 else 1.0 if t > 1.0 else float(t)


def progress(t: float) -> float:
    """Cubic ease-out on a clamped 0..1 progress."""
    t = _clamp(t)
    return 1.0 - (1.0 - t) ** 3


def reveal_progress(elapsed_s: float, row: int, *, duration_ms: int,
                    stagger_s: float, cap_s: float) -> float:
    """Paint progress of row `row`, `elapsed_s` after the list entrance started.

    Rows start in reading order, `stagger_s` apart, but the delay is capped at `cap_s`
    so a long list never takes longer than one row plus the cap.
    """
    duration = ms(duration_ms)
    if duration <= 0:
        return 1.0
    delay = min(max(0, row) * stagger_s, cap_s)
    return progress((elapsed_s - delay) / (duration / 1000.0))


def scroll_duration(distance_px: float) -> int:
    """Eased scroll time for a jump, bounded; 0 when motion is off (jump instantly)."""
    if not ENABLED:
        return 0
    return int(max(SCROLL_MIN_MS, min(SCROLL_MAX_MS,
                                     SCROLL_MIN_MS + abs(distance_px) * SCROLL_MS_PER_PX)))
