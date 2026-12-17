# Break-UI — post-production run

- **Date:** 2026-12-17
- **Command:** `.venv\Scripts\python.exe tools\break_ui.py`
- **Exit code:** 0
- **Widths:** 200 / 320 / 600 / 820 px, selected and unselected rows
- **Corpus:** 21 hostile cases (the 17 from the baseline plus 4 new feature/note rows in CJK and emoji)
- **Baseline:** `docs/qa/break-ui-baseline.md` (commit `16801eb`)

Cells read `before -> after` as the count of OVERFLOW + VANISHED findings for that case at that width.
`new` means the case was added after the baseline.

| Case | 200px | 320px | 600px | 820px | Fixed? |
|---|---|---|---|---|---|
| long filename | 0 -> 0 | 0 -> 0 | 0 -> 0 | 0 -> 0 | n/a |
| 300-char path | 0 -> 0 | 0 -> 0 | 0 -> 0 | 0 -> 0 | n/a |
| email path | 0 -> 0 | 0 -> 0 | 0 -> 0 | 0 -> 0 | n/a |
| unicode name | 0 -> 0 | 0 -> 0 | 0 -> 0 | 0 -> 0 | n/a |
| rtl title | 0 -> 0 | 0 -> 0 | 0 -> 0 | 0 -> 0 | n/a |
| long badge | 0 -> 0 | 0 -> 0 | 0 -> 0 | 0 -> 0 | n/a |
| badge + sub | 0 -> 0 | 0 -> 0 | 0 -> 0 | 0 -> 0 | n/a |
| quick long | 0 -> 0 | 0 -> 0 | 0 -> 0 | 0 -> 0 | n/a |
| web query | 0 -> 0 | 0 -> 0 | 0 -> 0 | 0 -> 0 | n/a |
| ai ask | 0 -> 0 | 0 -> 0 | 0 -> 0 | 0 -> 0 | n/a |
| one char | 0 -> 0 | 0 -> 0 | 0 -> 0 | 0 -> 0 | n/a |
| empty title | 0 -> 0 | 0 -> 0 | 0 -> 0 | 0 -> 0 | n/a |
| feature row | 0 -> 0 | 0 -> 0 | 0 -> 0 | 0 -> 0 | n/a |
| feature long | 0 -> 0 | 0 -> 0 | 0 -> 0 | 0 -> 0 | n/a |
| info row | 0 -> 0 | 0 -> 0 | 0 -> 0 | 0 -> 0 | n/a |
| command row | 0 -> 0 | 0 -> 0 | 0 -> 0 | 0 -> 0 | n/a |
| notes row | 0 -> 0 | 0 -> 0 | 0 -> 0 | 0 -> 0 | n/a |
| feature cjk | new -> 0 | new -> 0 | new -> 0 | new -> 0 | n/a |
| feature emoji | new -> 0 | new -> 0 | new -> 0 | new -> 0 | n/a |
| note cjk | new -> 0 | new -> 0 | new -> 0 | new -> 0 | n/a |
| note long cjk | new -> 0 | new -> 0 | new -> 0 | new -> 0 | n/a |

## Supplementary checks

```
empty model: rows=0 first=None selectable=-1
1000 model: rows=1002 build=4.9 ms read=0.1 ms
empty viewport: ink 0..595 (0 results, no crash)
500 model: rows=500 last-row ink 4..815
```

- **Empty viewport:** a `SmoothListView` with a zero-row model grabs and paints without a crash; its ink stays inside the 600 px viewport.
- **500 rows:** `ResultModel.set_results(500, sections=False)` reports exactly 500 rows and the last row paints inside 820 px.
- **1000 rows:** the sectioned model still builds and reads in single-digit milliseconds.

## Findings

**0 OVERFLOW, 0 VANISHED.** Nothing needed a layout fix: the row painter already elides every text run with `QFontMetrics.elidedText`, caps the badge at 40% of the row, and clamps the title area to a 24 px minimum. The baseline recorded the same zero findings, so this run confirms the invariants rather than repairing them; the four new hostile cases are now permanent regression guards in `tests/test_break_ui.py`.

open P0/P1: 0
