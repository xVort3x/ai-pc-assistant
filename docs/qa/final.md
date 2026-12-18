# Final QA — flux launcher overhaul

- **Date:** 2026-12-18
- **Interpreter:** `.venv\Scripts\python.exe` — Python 3.15.2, PySide6 6.12.0
- **Scope:** Tasks 1–15 of the overhaul plan (`2026-12-17-flux-launcher-overhaul.md`)

## Full suite

| | Baseline (start of overhaul) | Final |
|---|---|---|
| Command | `.venv\Scripts\python.exe -m pytest tests -q -p no:cacheprovider` | `.venv\Scripts\python.exe -m pytest tests -q -p no:cacheprovider --tb=short` |
| Collected | 972 | 1119 |
| Result | 969 passed, 3 failed in 1014.21s (16:54) | **1119 passed, 0 failed in 78.72s (1:18)** |

Baseline is in `docs/qa/baseline.md` (the three pre-existing failures were repaired in Task 1).

### Test-infrastructure fix found while closing Task 15

The first Task 15 full-suite runs took hours and stalled after ~70% because tests that showed a
`LauncherWindow` left thousands of child widgets alive; every later `theme.apply_theme()` call
re-polished all of them. `tests/conftest.py::_drop_test_widgets` now closes and deletes every
top-level widget after each test and flushes deferred deletions
(`QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)`). With that, the same suite
runs in 78.72 s.

One Task 9 test (`tests/test_search_bubble.py::test_radius_is_a_bubble_while_small`) had a
hard-coded radius of 16; `glass.RADIUS` is now `theme.PANEL_RADIUS` (12), so the assertion reads
`float(theme.PANEL_RADIUS)`.

## Golden visual matrix

- **Tool:** `.venv\Scripts\python.exe tools\capture_launcher.py` (defaults to `docs/qa/golden/`)
- **Output:** 17 PNG frames + `docs/qa/golden/index.html`
- **Matrix:** width 600 / 820 px × scale 1.0 / 2.0 × theme midnight / light × surface
  results / settings = 16 shots, plus `600_1.0_midnight_results_motion-0` (`animations_enabled
  = False`). The 200% frames are a 2x raster render; text-scale stress is the Settings 200% test.
- **Tests:** `tests/test_visual_matrix.py` — 21 tests: 17 per-shot non-blank/in-bounds checks,
  2 double-size renders (`results`, `settings`), motion-on vs motion-off final-frame pixel
  equality, and `test_settings_fits_at_200_percent` (640 px minimum width, 2x font, stays
  within max width, all 8 page buttons visible).
- **Targeted run:** `tests/test_visual_matrix.py tests/test_feature_icons.py tests/test_design_tokens.py`
  → 28 passed.

## Break-UI

- `tools/break_ui.py` exit code 0, **open P0/P1: 0**; 21 hostile cases at 200 / 320 / 600 / 820 px
  and selected/unselected rows all read 0 OVERFLOW / 0 VANISHED after the fix.
- Before/after: `docs/qa/break-ui-baseline.md` → `docs/qa/break-ui-post.md`
- Permanent worst-case tests: `tests/test_break_ui.py`.

## Deterministic `.exe` classification

Scored on `tests/fixtures/exe_labels.json` (41 labeled rows):

| tp | fp | fn | tn | precision | recall | accuracy |
|---|---|---|---|---|---|---|
| 30 | 1 | 0 | 10 | 0.968 | 1.000 | 40/41 (0.976) |

## Counts

- **Tests:** 1119 passed, 0 failed (`tests/`), up from 972 at baseline (+147 new tests).
- **Golden frames:** 17 PNG + 1 HTML index in `docs/qa/golden/`.
- **Docs index:** `docs/INDEX.md` lists every doc under `docs/` (checked by
  `tests/test_docs_memory.py`).

## Platform note (fake-verified)

This bench is Windows-only for hotkeys, `SendInput`, DPAPI and Everything IPC. UI tests run with
`QT_QPA_PLATFORM=offscreen` and `FakeBackend`; those OS surfaces are **fake-verified** here, not
exercised on a live desktop. Nothing real is launched by the suite.

## Evidence map

| Claim | Evidence |
|---|---|
| Full suite green | this file; `docs/qa/baseline.md` |
| Golden matrix | `docs/qa/golden/index.html`, `tools/capture_launcher.py`, `tests/test_visual_matrix.py` |
| Break-UI post | `docs/qa/break-ui-post.md`, `tests/test_break_ui.py` |
| Classification quality | `tests/test_app_classify.py`, `tests/fixtures/exe_labels.json` |
| Motion audit | `docs/qa/motion-audit.md`, `tests/test_motion_audit.py` |
| Memory / docs index | `docs/qa/memory-audit.md`, `docs/INDEX.md`, `tests/test_docs_memory.py` |
| Research applied | `docs/research/launcher-research.md`, `tests/test_docs_research.py` |
| Tracker | `PROJECT_PLAN.md` (all overhaul rows `Done`) |
