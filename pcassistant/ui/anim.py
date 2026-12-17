"""Opening/closing motion for the launcher, ported from the Siri Plus Launchpad idea.

The sequence is: a small circle zooms in with a little overshoot, stretches into a
bar, the bar unfolds downwards into the full panel, and the content fades in.
Closing is the reverse: content fades, the panel folds up into the bar, the bar
collapses back to a dot.

Everything here is pure maths (no Qt), so the timings can be tested directly.
"""
from __future__ import annotations

from . import motion

INTRO_MS = 150                 # siriPillIntroMs (fast: the launcher must be usable at once)
OUTRO_MS = 110                 # siriPillOutroMs
INTRO_DIAMETER = 84            # the circle / bar height, in px
INTRO_CIRCLE = 0.45            # kIntroCircle: fraction of the intro spent on the circle
BACK_OUT = 1.70158             # c1 for the overshoot


def _intro_instant() -> bool:
    """Reduced motion: the intro is already at its end state."""
    return motion.ms(INTRO_MS) == 0


def _outro_instant() -> bool:
    """Reduced motion: the outro is already at its end state."""
    return motion.ms(OUTRO_MS) == 0


def _clamp(t: float) -> float:
    return 0.0 if t < 0.0 else 1.0 if t > 1.0 else t


def lerp(a: float, b: float, t: float) -> float:
    return a + (b - a) * t


def ease(t: float) -> float:
    """Cubic ease-out (the reference's Ease())."""
    t = _clamp(t)
    return 1.0 - (1.0 - t) ** 3


def ease_in_out(t: float) -> float:
    t = _clamp(t)
    return 4.0 * t ** 3 if t < 0.5 else 1.0 - (-2.0 * t + 2.0) ** 3 / 2.0


def back_out(t: float, c1: float = BACK_OUT) -> float:
    """Overshoot then settle (the reference's BackOutK())."""
    t = _clamp(t)
    if t == 0.0:
        return 0.0
    if t == 1.0:
        return 1.0
    return 1.0 + (c1 + 1.0) * (t - 1.0) ** 3 + c1 * (t - 1.0) ** 2


# ---- intro timeline -------------------------------------------------------
def intro_scale(t: float) -> float:
    """PillIntroScale: the circle zooms from nothing with a back-out overshoot."""
    if _intro_instant():
        return 1.0
    return back_out(_clamp(t / INTRO_CIRCLE))


def intro_width(t: float) -> float:
    """PillIntroWidth: the circle stretches sideways into the bar."""
    if _intro_instant():
        return 1.0
    return ease((t - 0.28) / 0.50)


def intro_height(t: float) -> float:
    """The bar unfolds downwards into the results panel."""
    if _intro_instant():
        return 1.0
    return ease_in_out((t - 0.46) / 0.54)


def intro_alpha(t: float) -> float:
    """PillIntroAlpha: the panel fades in almost immediately."""
    if _intro_instant():
        return 1.0
    return _clamp(t / 0.12)


def intro_content(t: float) -> float:
    """Rows/answer fade in once the panel is mostly open."""
    if _intro_instant():
        return 1.0
    return ease((t - 0.30) / 0.70)


# ---- outro timeline -------------------------------------------------------
def outro_content(t: float) -> float:
    if _outro_instant():
        return 0.0
    return 1.0 - _clamp(t / 0.18)


def outro_height(t: float) -> float:
    if _outro_instant():
        return 1.0
    return ease_in_out((t - 0.10) / 0.45)


def outro_width(t: float) -> float:
    if _outro_instant():
        return 1.0
    return ease_in_out((t - 0.30) / 0.50)


def outro_scale(t: float) -> float:
    if _outro_instant():
        return 0.0
    if t >= 1.0:
        return 0.0
    return 1.0 - ease_in_out((t - 0.78) / 0.22)


def outro_alpha(t: float) -> float:
    if _outro_instant():
        return 0.0
    if t >= 1.0:
        return 0.0
    return 1.0 - _clamp((t - 0.80) / 0.20)


# ---- geometry -------------------------------------------------------------
def intro_box(full: tuple[float, float, float, float], t: float,
              diameter: float = INTRO_DIAMETER) -> tuple[float, float, float, float]:
    """Window rect (x, y, w, h) at intro progress `t`, anchored top-centre on `full`."""
    fx, fy, fw, fh = full
    circle = diameter * max(0.0, intro_scale(t))
    w = lerp(circle, fw, intro_width(t))
    h = lerp(circle, fh, intro_height(t))
    return fx + (fw - w) / 2.0, fy, w, h


def outro_box(full: tuple[float, float, float, float], t: float,
              diameter: float = INTRO_DIAMETER) -> tuple[float, float, float, float]:
    """Window rect at outro progress `t`, ending as a dot on the top centre."""
    fx, fy, fw, fh = full
    scale = max(0.0, outro_scale(t))
    w = lerp(diameter, fw, 1.0 - outro_width(t)) * scale
    h = lerp(diameter, fh, 1.0 - outro_height(t)) * scale
    return fx + (fw - w) / 2.0, fy, w, h


def _best_match(boxes, target) -> float:
    """Progress in [0, 1] whose box (w, h) is closest to `target`'s, on a 0.01 grid."""
    best_t, best_err = 0.0, float("inf")
    for i, box in enumerate(boxes):
        err = (box[2] - target[2]) ** 2 + (box[3] - target[3]) ** 2
        if err < best_err:
            best_t, best_err = i / 100.0, err
    return best_t


def match_intro(full, box, diameter: float = INTRO_DIAMETER) -> float:
    """Intro progress producing (nearly) `box` — where a reversed summon resumes from."""
    return _best_match([intro_box(full, i / 100.0, diameter) for i in range(101)], box)


def match_outro(full, box, diameter: float = INTRO_DIAMETER) -> float:
    """Outro progress producing (nearly) `box` — where a mid-intro dismiss resumes from."""
    return _best_match([outro_box(full, i / 100.0, diameter) for i in range(101)], box)


def box_radius(w: float, h: float, panel_radius: float, height_progress: float) -> float:
    """Circle while small, then quickly settle to the panel radius as the height opens up."""
    hp = _clamp(height_progress)
    pill = min(w, h) / 2.0
    return panel_radius + (pill - panel_radius) * (1.0 - hp) ** 3
