# Motion audit

Every launcher animation, one table. Durations were read from the modules (not estimated),
and `tests/test_motion_audit.py` pins them: nothing over 250 ms except the bounded scroll
(320 ms max), and every duration collapses to zero when `settings.animations_enabled` is off.

The single switch is `pcassistant/ui/motion.py`: `ENABLED` is mirrored from the setting by
`LauncherWindow._apply_motion_setting()` at startup and whenever Settings are applied.
Callers use `motion.ms(...)` at use time, never an imported copy of `ENABLED`.

| Surface | File · constant | Before | After | Why | Reduced motion |
|---|---|---|---|---|---|
| Launcher open | `ui/anim.py` · `INTRO_MS` = 150 | 150 ms | 150 ms, through `motion.ms` | Fast enough that the launcher is usable at once; time functions return the end frame when off | `intro_*` return final values; `_begin_intro` shows the full panel and returns |
| Launcher close | `ui/anim.py` · `OUTRO_MS` = 110 | 110 ms | 110 ms, through `motion.ms` | Closing should feel quicker than opening | `outro_*` return final values; `_dismiss` hides at once |
| Row entrance | `ui/smooth.py` · `REVEAL_MS` | 0 (off) | 140 ms | First paint after summon / mode switch feels alive without costing a keystroke | `start_reveal()` returns early; `reveal_for()` is 1.0 |
| Row stagger | `ui/smooth.py` · `REVEAL_STAGGER` | 0.0 s | 0.015 s | Reading-order settle, 15 ms per row | not started |
| Row stagger cap | `ui/smooth.py` · `REVEAL_CAP` | 0.0 s | 0.09 s | Long lists finish in one row + cap, never longer | not started |
| Eased scroll | `ui/smooth.py` · `SmoothScroller.scroll_to` | `90 + distance*0.45`, clamped 90–320 | `motion.scroll_duration(distance)`, same bounds | Long jumps don't rush; rapid notches don't stutter | duration 0 → jump straight to the target |
| Reveal trigger sites | `ui/main_window.py` · `_set_mode`, `_apply`, `summon` | 3 `start_reveal()` calls per summon | 1 (`_reveal_pending` consumed in `_apply`) | One entrance, not three restarts | not started |
| Hover band glide | `ui/hover_band.py` · `GLIDE_MS` | 110 ms | 110 ms, through `motion.ms` | Band follows the pointer without teleporting between rows | band rect set immediately |
| Hover band tint | `ui/hover_band.py` · `_BAND_ALPHA` | literal 26 | `theme.HOVER_ALPHA` | One hover alpha shared with result rows | unchanged |
| Details / preview slide | `ui/panel_anim.py` · `SLIDE_MS` | 180 ms | 180 ms, through `motion.ms` | Companion panels settle into place instead of popping | widget moved to target, opacity 1 |
| Body swap fade | `ui/panel_anim.py` · `FADE_MS` | 120 ms | 120 ms, through `motion.ms` | Preview/answer bodies cross-fade on arrow keys | effect dropped, content at full opacity |
| Overlay pop | `ui/panel_anim.py` · `POP_MS` | 140 ms | 140 ms, through `motion.ms` | Actions menu and language picker rise into place | widget moved to target, no effect |
| Focus underline | `ui/main_window.py` · `_focus_anim` 190 ms | 190 ms | 190 ms | Already gated by `_animate`; left as is | opacity jumps to target |
| Toast in / out | `ui/main_window.py` · 160 / 130 ms | 160 / 130 ms | 160 / 130 ms | Already gated by `_animate`; short opacity/position only | toast placed and hidden without animation |

## Findings fixed

- The row entrance was dead code (`REVEAL_MS = 0`): the stagger existed but never ran. It now runs only on the first paint of a summon, a mode switch, or the first results of a query.
- `start_reveal()` was called three times per summon, restarting the entrance each time. The duplicate call sites were removed; `_reveal_pending` is the one trigger.
- Scroll, hover band, panel helpers and the window intro/outro each had their own hard-coded duration. They all read `motion` now, so the reduced-motion setting reaches them in one place.
- Durations were already short (≤ 190 ms). The audit found nothing that needed cutting for speed; the work was unification and making reduced motion actually collapse the entrance, not just the window.

## Verification

- `tests/test_motion_audit.py` (6 tests): duration ceiling, motion-off collapse, reveal math bounds, reveal trigger count, panel helper snap, settings wiring.
- `tests/test_motion.py tests/test_anim.py tests/test_hover_band.py`: 29 passed with the audit file included.
