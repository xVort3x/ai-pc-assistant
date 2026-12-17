# Break-UI — baseline (current launcher)

- **Date:** 2026-12-17
- **Commit:** `16801eb` (after Task 1 baseline repairs)
- **Command:** `.venv\Scripts\python.exe tools\break_ui.py`
- **Exit code:** 0
- **Widths:** 200 / 320 / 600 / 820 px, selected and unselected rows
- **Corpus:** 17 hostile cases — long filename, 300-char path, email path, CJK+emoji+ZWSP, RTL, long badge, badge+subtitle, quick action with shortcut, web query, AI ask, one char, empty title, feature rows, info row, command row, notes row

## Findings

**0 OVERFLOW, 0 VANISHED.** Every painted row stays inside its width and every non-empty title draws visible ink at all four widths.

Row painter (`ResultDelegate._paint_row`) already elides titles/subtitles/badges with `QFontMetrics.elidedText` and clamps badge width to 40% of the row; the banner cases paint cleanly.

## Model health

```
empty model: rows=0 first=None selectable=-1
1000 model: rows=1002 build=2.2 ms read=0.1 ms
```

## Gaps observed (not paint overflow; tracked in later tasks)

- `Kind.FEATURE` rows fall through to `_letter_tile` placeholders instead of their feature glyph (Task 6).
- `Kind.QUICK` keycap overlays and narrow-row subtitle legibility are design polish (Tasks 9–10), not overflow.

Upstream raw output was captured, read, and folded into this report; the raw file was removed.
