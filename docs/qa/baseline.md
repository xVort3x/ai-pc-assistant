# Baseline — full suite before the overhaul

- **Date:** 2026-12-17
- **Interpreter:** `.venv\Scripts\python.exe` → Python 3.15.2, PySide6 6.12.0
- **Command:** `.venv\Scripts\python.exe -m pytest tests -q -p no:cacheprovider`
- **Collected:** 972 tests
- **Result:** 969 passed, 3 failed in 1014.21s (16:54)

## Pre-existing failures and repairs

| Test | Failure | Repair |
|---|---|---|
| `tests/test_plugins_router.py::test_app_search_ranking_and_usage_boost` | `"vsc"` returned the `Projects` feature (keyword `vscode` prefix scored 800) instead of `Visual Studio Code` (initials score 58). | `core/features.py::name_tier` now grants the prefix tier only for the feature **title**; keyword prefixes fall back to the ≤55 safety net, so app initials win. |
| `tests/test_v5.py::test_ctrl_shift_v_opens_clipboard_history_and_copies` | Clipboard view (`clip `) selected the `Clipboard history` feature row (keyword `clip` exact = 950) above history rows (900), so Enter never copied the item. | `plugins/clipboard.py` history/empty rows score 960, above the feature tier, so the first history row is the selected row in clipboard view. |
| `tests/test_v5.py::test_f1_opens_the_dedicated_help_window_and_escape_closes_it` | `HelpPanel` lacked `WindowDoesNotAcceptFocus`. | `ui/help_panel.py` adds `Qt.WindowType.WindowDoesNotAcceptFocus` to the window flags. |

Verification after repair: the three tests and `tests/test_features.py` + `tests/test_v5.py` pass (31 passed in 3.26s).

## Platform note

This bench is Windows-only for hotkeys, `SendInput`, DPAPI and Everything IPC. UI tests run with `QT_QPA_PLATFORM=offscreen` and `FakeBackend`; those OS surfaces are **fake-verified** here, not exercised on a live desktop.
