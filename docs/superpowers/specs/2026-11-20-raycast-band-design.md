# Raycast continuous-band look + drag/drop + full dark mode

Date: 2026-11-20
Status: implemented (all four phases; 685 tests passing)
Approach chosen by user: **B — new band shell**. User said "option b, i approve" (twice).

## Intent & why
The user wants the launcher to look like the Raycast screenshot they attached:
one continuous dark band across the top of the screen — search glyph on the left,
"Search for apps or commands…" placeholder, "Quick AI · Tab" pill on the right —
with results dropping down below it. Everything in the launcher, from the band to
the settings page, must be dark. Results must be draggable out to Explorer/other
apps (Raycast-style). This is a **visual/shell** change; the search/index/notes/
preview *engines* built earlier stay as they are.

The reference screenshots are:
- `Screenshot 2026-11-20 144937.png` — the continuous band (band styling target).
- `Screenshot 2026-11-20 152243.png` — the Jarvis voice orb/waveform (NOT part of
  this task; that discussion belonged to another agent).

## Goals
1. Main launcher window = one continuous rounded dark band: no tabs row, no crumb
   row, no gear button breaking the strip, no focus line, no separators inside it.
2. The band visually matches the screenshot: leading mark glyph, hairline separator,
   search field, trailing "Quick AI" label + "Tab" key cap. All existing actions
   (Files toggle, type filter, menu, clear) survive behind keyboard/menu access.
3. Results list drops directly under the band as part of the same panel.
4. Drag a file result out of the launcher (Explorer, another app, etc.); drop a
   file back onto the launcher to open it.
5. Every visible surface is dark: band, results, details pane, answer page,
   settings dialog, quick note, notes panel, help, language popup, tooltips, menus.

## Non-goals / anti-goals
- No change to search/index/frecency/preview/notes logic or their data stores.
- No Jarvis orb, waveform, alarm, or "open apps by voice" work (other agent's scope).
- No new runtime dependencies (PySide6 only) and no upstream Raycast code/assets.
- Keyboard navigation, hotkeys, and existing shortcuts must not regress.
- No data loss; settings migrations remain compatible.

## Constraints found in the code
- `LauncherWindow` (main_window.py) builds: `bar` (searchwrap + gear) → `focus_line`
  → `tabs_wrap` → `crumb_wrap` → `sep1` → `body_row` (stack of list/answer + details
  pane) → `sep2` → stretch. Width 820 (600 compact); `LIST_H=430`.
- `_fit_window`, `_fit_list`, `_list_room`, `_snapped_rows_height`, `_chrome_height`,
  `_apply_compact` all compute geometry from this layout — any shell change must
  keep them coherent.
- `_set_mode`, `_go_up`, `_open_actions`, `_open_type_menu`, `_open_gear_menu`,
  `_open_notes`, `open_settings`, and the `eventFilter` key handling are the real
  feature surface; the visible chips/tabs are only affordances for them.
- The global QSS (theme.py) already styles QDialog, QCheckBox, QMenu, QToolTip etc.
  in dark colors; `settings_dialog.py` additionally sets `_dark_palette()`. The
  settings page is likely already dark — verification, not rewrite, is needed.
- `paint_glass` (glass.py) paints one flat rounded panel used by all surfaces.
- `smooth.py` already has a **drag/drop skeleton** I added earlier: `mousePressEvent`,
  `mouseMoveEvent` (starts a `QDrag` with `QMimeData` file URLs for `OPEN_PATH`
  rows), `dragEnterEvent`, `dropEvent` (accepts file URLs), and an `open_result`
  callback slot. It is NOT linked to the launcher's `controller.activate` path yet.

## Approaches considered
- **A — In-place re-layout** (restyle current widgets): rejected. Keeps tabs/crumbs
  chrome that fights the reference and is fiddlier than replacing it.
- **B — New band shell** (chosen): a dedicated `BandShell` QWidget owns the strip
  and the results list; old chrome widgets are hidden/removed from the main panel;
  all actions reachable by the existing keyboard shortcuts and menus.
- **C — Hybrid** (band + details folded into a row): rejected — cramped and the
  user asked for one continuous band, not a split surface.

## Build plan (handed to writing-plans)

### Phase 1 — Band shell
- New `pcassistant/ui/band_shell.py`: `BandShell(QWidget)` with objectName
  `band`; fixed height ~56; contains: `mark` glyph (leading), `searchsep`,
  `QLineEdit` (objectName `search`, placeholder "Search for apps or commands…"),
  `clear_btn`, trailing `QLabel("Quick AI")` + `QLabel("Tab", objectName "key")`.
  The rest of the action buttons (Files/type/menu) become menu items or shortcuts,
  not visible chips inside the band. The shell owns the `SmoothListView` results
  below it, inside the same rounded panel.
- In `main_window.py`: instantiate `BandShell`; connect its search field to the
  existing search/edit path; route its list signals to the existing `model`,
  delegate, `_on_selection`, `_activate`. Hide `tabs_wrap`, `crumb_wrap`,
  `focus_line`, `sep1`, `sep2`, `chip`, `ai_chip`, `mode_btn`, `type_btn`, and the
  gear from the visible band. Keep their handlers live via keyboard/menus.
- Keep `details_pane` but move it into the right side of the results area (or
  collapse it by default in the band look); update `_fit_window`/`_fit_list`/
  `_chrome_height`/`_apply_compact` for the new geometry.
- Update `theme.py` with band QSS (`QWidget#band`, `QLabel#quickai`, etc.).

### Phase 2 — Drag and drop
- In `main_window.py`: after creating the list, wire `self.list.open_result =
  self._open_dropped` — a method that builds a `Result` (Kind.FILE,
  ActionType.OPEN_PATH) and calls the same `controller.activate`/`_handle` path as
  Enter, so policy and sounds are identical.
- Keep `dragEnterEvent`/`mouseMoveEvent`/`dropEvent` in `smooth.py`; ensure drops
  of non-file mime data are ignored and no row activation happens on a drop.
- Add tests: drag mime construction from a file result; drop → `open_result`
  called with the right path; no-op on empty/trash/wrong mime.

### Phase 3 — Dark mode everywhere
- Audit and fix, in this order: `band_shell.py` (new, dark by construction),
  `main_window.py` (answer page, toasts, details pane), `settings_dialog.py`
  (verify `_dark_palette` covers every page/widget; add missing roles),
  `preview_panel.py`/`preview_web.py` (paper HTML must be dark in dark mode),
  `notes_panel.py`/`quick_note.py`, `help_panel.py`, `language_popup.py`,
  `clipboard_panel.py`, `dialogs.py`, `actions_popup.py`.
- Add one QSS rule set in `theme.py` for any widget still using light defaults.
- Verify by offscreen render of each surface with the dark palette.

### Phase 4 — Verify & document
- Extend `tests/test_launcher_window.py` (or new `test_band_shell.py`) for band
  layout and drag/drop; run full suite (target: no regressions from 678 passing).
- Offscreen renders of band + results + settings; screenshot report under
  `%LOCALAPPDATA%\Temp\opencode\before_after\`.
- Update README (band UI + drag/drop) and this spec status to "implemented".
- Restart launcher onto the new build.

## Builder-check resolutions (my calls, not user decisions)
A fresh engineer read the doc and raised three points. These are minor/sensible
builder calls and are resolved here; none changes the approved approach:
1. **Drops land on the whole launcher, not only the list.** In compact/idle state
   the stack is hidden (height 0), so list-only `dropEvent` would be unreachable.
   `BandShell` (and the top-level window) accepts file URLs and routes them to
   `open_result`; the list handlers remain as a convenience.
2. **Folder jumps move to the gear menu.** `build via _select_tab` had no keyboard
   shortcut — only `TabButton.click`. Add a "Folders" submenu to `_open_gear_menu`
   listing the TABS entries (Home/Desktop/Downloads/Documents/…), so removing the
   visible tabs does not regress browsing.
3. **Placeholder stays dynamic outside the default state.** The band shows the
   static "Search for apps or commands…" in Apps mode, but Quick AI, Files mode,
   and clipboard mode still swap the placeholder (and light the Quick AI pill),
   because those signals are functional, not decoration.

## Open questions for the user (none blocking the build)
None. Approach B was explicitly approved ("option b, i approve" + "continue").
These three resolutions were settled as builder calls; the user can override any
of them while reading the plan.
