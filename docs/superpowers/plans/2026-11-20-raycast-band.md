# Raycast band + drag/drop + dark mode — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace the launcher's stacked chrome with one continuous dark Raycast-style band, wire drag/drop of file results, and make every launcher surface dark.

**Architecture:** New `BandShell` widget owns the search strip (mark · rule · field · Quick AI · Tab pill); `main_window` keeps every existing widget reference and handler so keyboard nav and tests survive. Tabs/crumbs/focus-line/separators are hidden; their actions move to the gear menu. Results flow directly under the band inside the same painted panel. Drag/drop reuses `smooth.py`'s `QDrag` skeleton and the launcher's existing `controller.activate` path.

**Tech Stack:** PySide6 (Qt widgets, QSS, QDrag/QMimeData), pytest, existing SQLite stores.

**Spec:** `docs/superpowers/specs/2026-11-20-raycast-band-design.md`

## Global Constraints
- No new runtime dependencies (PySide6 only). No upstream Raycast code/assets.
- Keep 678 existing tests passing; update only tests whose pinned values the design intentionally changes.
- Preserve every widget attribute and signal handler used by `main_window` and tests (`search_wrap`, `gear_btn`, `edit`, `search_sep`, `type_btn`, `mode_btn`, `ai_chip`, `crumb_wrap`, `details_pane`).
- Keyboard shortcuts and hotkeys must not regress. No data-store changes.

## Review Focus
- Files-mode placeholder must stay the path, Quick AI/clipboard modes must still signal — band text is static only in default Apps mode. → `test_band_shell.py` placeholder test.
- Dropping a file on an idle (hidden-list) window must still open it — drops accepted on the window, not only the list. → `test_band_shell.py` window-drop test.
- Dropping wrong mime data must be a no-op, not an activation. → `test_band_shell.py` wrong-mime test.
- Folder jumps must survive removal of visible tabs. → `test_band_shell.py` gear Folders submenu test.
- Preview document surface must be dark without breaking CSP/no-JS guarantees. → `test_preview_web.py` updated CSS test.

---

### Task 1: Band shell widget
**Files:** Create `pcassistant/ui/band_shell.py`; Modify `pcassistant/ui/main_window.py`, `pcassistant/ui/theme.py`; Test `tests/test_band_shell.py`

**Interfaces:**
- Produces: `BandShell(QWidget)` with children `.mark`, `.sep` (objectName `searchsep`), `.edit` (objectName `search`), `.clear_btn`, `.chip`, `.ai_chip`, `.type_btn`, `.mode_btn`, `.quick_ai`, `.tab_cap` (objectName `key`), `.hint`.
- Consumes: `icons.glyph`, `theme.ACCENT/MUTED`, `theme.QSS`.

- [ ] **Step 1: Write failing tests** in `tests/test_band_shell.py`: default Apps placeholder == "Search for apps or commands…"; band exposes `edit`/`quick_ai`/`tab_cap`; `main_window` hides `tabs_wrap`/`crumb_wrap`/`focus_line` and keeps `gear_btn` outside the band; gear menu has a "Folders" submenu.
- [ ] **Step 2: Run to verify they fail.**
- [ ] **Step 3: Create `band_shell.py`** — move the search-bar construction from `main_window._build` into `BandShell`, add trailing `Quick AI` + `Tab` cap, keep all child object names.
- [ ] **Step 4: In `main_window._build`**, replace `search_wrap = QWidget()` with `BandShell()`; alias its children to the existing attributes; hide `tabs_wrap`, `crumb_wrap`, `focus_line`, `sep1`, `sep2`; place `gear_btn` as a sibling after the band.
- [ ] **Step 5: Update `_sync_placeholder`** so default Apps mode shows the new text while Files/Quick AI/clipboard keep their dynamic text.
- [ ] **Step 6: Add QSS** for `#band` (continuous strip, no inner box), `#quickai`, and tab cap in `theme.py`.
- [ ] **Step 7: Add "Folders" submenu** to `_gear_menu` listing TABS entries → `_select_tab` / `_browse`.
- [ ] **Step 8: Update pinned tests** (`test_v5.py` placeholder-after-quick-AI assertion; `test_ui_v2.py` compact-header assertion) to the new band text/visibility, then run all band tests to PASS.
- [ ] **Step 9: Run full suite** — expect no regressions beyond updated assertions.

### Task 2: Drag and drop
**Files:** Modify `pcassistant/ui/smooth.py` (skeleton already present), `pcassistant/ui/main_window.py`; Test `tests/test_band_shell.py`

**Interfaces:**
- Consumes: `SmoothListView.open_result: Callable[[Result], None] | None` (already in `smooth.py`).
- Produces: `LauncherWindow._open_dropped(result)` → `controller.activate` + `_handle`.

- [ ] **Step 1: Write failing tests**: drop of a file URL on the window calls `open_result` with a `Kind.FILE`/`OPEN_PATH` Result at that path; wrong mime is a no-op; drag from a file row builds `QMimeData` with the file URL.
- [ ] **Step 2: Run to verify they fail.**
- [ ] **Step 3: In `main_window.__init__`**, set `self.list.open_result = self._open_dropped`; enable `setAcceptDrops(True)` on the window; add `dragEnterEvent`/`dropEvent` on `LauncherWindow` that route file URLs to `_open_dropped`.
- [ ] **Step 4: Implement `_open_dropped`** building a `Result` (as at line 1758) and calling `controller.activate`/`_handle`.
- [ ] **Step 5: Run band/drop tests to PASS**, then full suite.

### Task 3: Dark mode on every surface
**Files:** Modify `pcassistant/ui/theme.py`, `pcassistant/ui/preview_web.py`, `tests/test_preview_web.py`; verify others.

**Interfaces:** Consumes `theme.QSS`. Produces dark `document_css()`.

- [ ] **Step 1: Write failing test** — update `test_document_css_keeps_the_paper_look` to require dark background/headings (no `#fdfdfb`/`#1a5fb4`), keep CSP assertions.
- [ ] **Step 2: Run to verify it fails.**
- [ ] **Step 3: Darken `document_css()`** — swap paper/heading/code colors to the dark palette; keep `Cascadia Mono` and CSP strings intact.
- [ ] **Step 4: Audit remaining surfaces** — confirm `settings_dialog.py`, `notes_panel.py`, `quick_note.py`, `help_panel.py`, `clipboard_panel.py`, `dialogs.py`, `details_pane.py` all call `setStyleSheet(theme.QSS)` / set a dark palette (they already do); add any missing `QPalette` roles in `theme.py` only where a light default leaks (e.g. `QPalette.Base` on dialogs).
- [ ] **Step 5: Run preview + full suite to PASS.**

### Task 4: Verify, document, restart
- [ ] **Step 1: Offscreen renders** of band (default/Files/Quick AI), settings dialog, preview — save PNGs under `%LOCALAPPDATA%\Temp\opencode\before_after\`, inspect via Read.
- [ ] **Step 2: Full suite** `pytest -q` → expect no failures.
- [ ] **Step 3: Update README** (band look + drag/drop) and mark spec status "implemented".
- [ ] **Step 4: Restart launcher** via `restart_quicknote.ps1` pattern; confirm new PID alive.
