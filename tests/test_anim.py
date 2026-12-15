"""Pure timing/geometry maths for the open/close motion."""
from pcassistant.ui import anim

FULL = (0.0, 100.0, 700.0, 400.0)


def test_intro_starts_as_nothing_and_ends_exactly_on_the_panel():
    x, y, w, h = anim.intro_box(FULL, 0.0)
    assert (w, h) == (0.0, 0.0) and x == FULL[2] / 2 and y == FULL[1]
    assert anim.intro_box(FULL, 1.0) == FULL


def test_intro_circle_overshoots_before_it_settles():
    assert anim.intro_scale(0.0) == 0.0
    assert anim.intro_scale(anim.INTRO_CIRCLE) == 1.0
    assert max(anim.intro_scale(t / 100) for t in range(1, 45)) > 1.0


def test_the_content_is_visible_early_so_the_launcher_is_usable_at_once():
    assert anim.intro_content(0.0) == 0.0
    assert anim.intro_content(0.29) == 0.0
    assert anim.intro_content(0.5) > 0.5
    assert anim.intro_content(1.0) == 1.0


def test_outro_starts_full_and_collapses_to_a_dot():
    assert anim.outro_box(FULL, 0.0) == FULL
    x, y, w, h = anim.outro_box(FULL, 1.0)
    assert w == 0.0 and h == 0.0 and x == FULL[2] / 2 and y == FULL[1]
    assert anim.outro_alpha(0.5) == 1.0 and anim.outro_alpha(1.0) == 0.0


def test_radius_is_a_pill_when_short_and_the_panel_radius_when_open():
    assert anim.box_radius(700, 84, 14, 0.0) == 42.0
    assert anim.box_radius(700, 400, 14, 1.0) == 14.0
    assert anim.box_radius(700, 400, 14, 0.8) < 20.0


def test_easing_endpoints_are_clean():
    for fn in (anim.ease, anim.ease_in_out, anim.back_out):
        assert fn(0.0) == 0.0
        assert fn(1.0) == 1.0


def _wh(box):
    return box[2], box[3]


def test_match_intro_recovers_the_current_frame():
    """Reversing a summon mid-flight must start from the box on screen, not t=0."""
    for t in (0.1, 0.3, 0.5, 0.7, 0.9):
        box = anim.intro_box(FULL, t)
        matched = anim.match_intro(FULL, box)
        mw, mh = _wh(anim.intro_box(FULL, matched))
        assert abs(mw - box[2]) < 12 and abs(mh - box[3]) < 12, (t, matched)
    assert anim.match_intro(FULL, FULL) == 1.0
    assert anim.match_intro(FULL, anim.intro_box(FULL, 0.0)) == 0.0


def test_match_outro_recovers_the_current_frame():
    for t in (0.15, 0.4, 0.6, 0.85):
        box = anim.outro_box(FULL, t)
        matched = anim.match_outro(FULL, box)
        mw, mh = _wh(anim.outro_box(FULL, matched))
        assert abs(mw - box[2]) < 12 and abs(mh - box[3]) < 12, (t, matched)
    assert anim.match_outro(FULL, FULL) == 0.0


def test_intro_frame_can_reverse_into_outro_without_a_snap():
    """Dismissing mid-intro: the outro's first frame is (nearly) the intro's last."""
    for t in (0.35, 0.55, 0.75):
        box = anim.intro_box(FULL, t)
        t_out = anim.match_outro(FULL, box)
        mw, mh = _wh(anim.outro_box(FULL, t_out))
        assert abs(mw - box[2]) < 40 and abs(mh - box[3]) < 40, (t, t_out)
