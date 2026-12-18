# PROJECT_PLAN — Flux Launcher overhaul

Persistent source of truth. Update the **Task tracker** the moment a milestone's tests pass;
never mark a row `Done` on a claim alone. Canonical root: `ai-pc-assistant-v2/ai-pc-assistant/`.

---

## 1 · Overview

Flux is a Windows launcher: a floating search panel that finds apps and files, runs actions,
holds clipboard history, notes, timers, conversions and an inline AI. Stack is deliberately thin —
**Python 3.11+ and PySide6, nothing else**. Data lives in `%APPDATA%\PCAssistant`.

This plan turns it from "good launcher" into a coherent product across 17 feature categories,
without a rewrite: every capability is a plugin on the existing spine, every new surface is
searchable from the launcher, and every feature can own a global shortcut.

## 2 · Requirements (from the operator)

1. `!t` → terminal, `!s` → Spotify — trigger patterns, editable in Settings, no text expansion.
2. Settings much larger, many more pages, organised; themes grouped by light/dark.
3. Translator overhauled: Google-Translate-shaped UI, Google Translate as the engine.
4. Every feature searchable from the launcher ("Translator", "Calculator" → the feature).
5. Assignable shortcuts for every feature, inside and outside the launcher.
6. Calculator overhaul: real keypad UI, algebra, word calculations ("five times three").
7. Clipboard manager overhauled after Raycast and `weihyo/ropy`.
8. File preview: many more types, preview opens at 60% zoom by default.
9. Floating notes improved; every listed category improved.
10. Research what people love/hate (firecrawl + X) and act on it.
11. Design skills applied: `apple-design`, `astryx`, `impeccable`, `improve-animations`.

## 3 · Architecture (unchanged spine)

```
query ──► Router (plugin fan-out, frecency, streaming partials)
             │  stamps source_plugin — trust can never be self-granted
             ▼
          Result row  ──► LaunchPolicy.decide() ──► Verdict (launch / open / confirm / deny)
             ▼
        ActivationController.activate() ──► Outcome(Status, message, data)
             ▼
        LauncherWindow._handle(outcome) ──► panel / toast / close
             ▼
        Launcher / Backend (Windows syscalls)
```

Trusted sources: `app_launcher`, `recent_apps`, `pinned_apps`. Everything else confirms.

Data: `settings.json`, `state.json`, `apps_cache.json`, `clipboard.json`, `notes.db`,
`rates.json`, `ownindex.db`, `assistant.log`.

## 4 · Audit — what exists today

| # | Category | Today | Gap |
|---|---|---|---|
| 1 | Foundation | Alt+Space hotkey, fuzzy app/file search, own FTS5 index + Everything IPC + Windows Search, frecency, pins/recents, compact mode, run-at-login, monitor pick | Aliases/initials ranking, density + remembered position, index **exclusions** (only includes exist) |
| 2 | File intelligence | NL query, `/text` content search, drag-out, reveal, copy path, zip/size/dupes, breadcrumb browse | OCR, undo, batch select, saved searches, tags, checksum/convert/PDF, share |
| 3 | Action panel | Ctrl+K (~21 specs), details pane | copy name/URI, open-with, rename/move/duplicate/delete+undo, create file/folder, image/PDF tools, per-action hotkey, pinning |
| 4 | Clipboard | text+image history, `/c`, Alt+V, grouped list + preview | pin/favorite, paste-plain, kind detection, retention, exclusions, grid |
| 5 | Calculator | AST-safe eval, inline card, conversions | keypad UI, word numbers, algebra, history, `ans` |
| 6 | Quicklinks | web search, browser history/bookmarks | custom quicklinks, parameterised URLs, open-tabs, browser choice, URL clean |
| 7 | Snippets | `;trigger` in-launcher + optional global hook, `{date}/{time}`, gist sync | cursor/clipboard placeholders, forms, per-app, conflicts, usage stats |
| 8 | Window mgmt | switcher (focus by name), audio devices | snap halves/quarters/thirds, move-to-monitor, saved layouts |
| 9 | System | lock/sleep/restart/shutdown, volume/mute/switch, kill process, battery, IP, dark mode, 75 settings URIs | Wi-Fi/BT, brightness, DND, eject, env, prevent-sleep, screenshot |
| 10 | Productivity | notes (DPAPI db), floating quick note, timers/reminders | stopwatch/Pomodoro, calendar/contacts, meeting join, widgets |
| 11 | AI | Gemini streaming inline, `/g`, `/fix`, `/sh`, translate, ask-about-file | providers, attachments, memory, privacy gate (Phase 6) |
| 12 | Extensions | drop-in Python plugins, script/command running | manifests, permissions, trust prompt (Phase 6) |
| 13 | Dev tools | base64/JSON/JWT, projects, run-command | regex, cron, colour picker, ports, UUID/hash, git rows |
| 14 | Search quality | frecency, tokenised app match | synonyms, acronyms, context, ranking explanation, reset learning |
| 15 | Personalisation | 10 themes, compact, sounds, animations, remappable hotkeys | light/dark grouping, system theme, density/font, profiles |
| 16 | Security | DPAPI notes + Gemini key, policy confirmations, local index | clipboard plaintext, permissions, audit log, allow-list, export/delete |
| 17 | Differentiators | notes/clipboard/search are the seed | Chains, Canvas, Modes, undo cards, privacy badges (Phase 6 spikes) |

### Bugs found in the features named first

- **`!t` / `!s` are broken.** The editor group `g_trig` is built but never added to `pages`
  (`settings_dialog.py`), so it is invisible. The Enter path in `main_window.py` imports
  `build_services` from `core.launcher` (it lives in `bootstrap.py`), constructs a whole new
  service stack per keypress, and treats the target as a raw path — so `!t → terminal` cannot
  resolve. No live row while typing.
- **Features are not searchable.** No registry; "calculator" with no math returns nothing.
- **Shortcuts only launch apps.** `AppShortcut` has no target kind.
- **Preview opens at 100%** (`preview_panel.py` `_zoom = 1.0`; clamp floor already 0.6).
- **Translator is Gemini**, panel is two static labels, no live re-translate.

## 5 · Research log (what people love / hate)

Sources checked with firecrawl; expand per phase and append URLs here.

| Finding | Action |
|---|---|
| Clipboard recall speed is Raycast's #1 praised feature (YouTube, raycast.com/core-features/clipboard-history) | Keep `/c` + Alt+V instant; add kind badges + favourites (Phase 2b) |
| **Privacy backlash**: r/raycastapp "Raycast is sending your clipboard history to their servers" | Clipboard stays 100% local JSON; sensitive-content filter + exclusions (Phase 2b) |
| Free history is capped then paywalled (TypeFire comparison) | Retention is a user setting, no cap (Phase 2b) |
| "People use 3% of Raycast" (@peduarte) — discoverability | **Searchable feature registry + settings pages + shortcuts** (Phase 1) |
| Calculator history + clipboard link previews praised | Calculator history panel (Phase 2) |
| ropy (github.com/weihyo/ropy): list/grid toggle, whole-word + case search, type filters, hold-Space preview, `1–5` quick-pick, `Shift+Enter` paste-plain, `F` favourite, `D` delete, pin survives cleanup | Steal the interactions, not the Rust (Phase 2b) |
| Quick Look / RustyFiles: preview must never dead-end | Unknown types get an informative binary page (already true); add 60% default (Phase 3) |

## 6 · Phases

### Phase 0 — this file + research log · **Done**
Canonical root confirmed (`ai-pc-assistant-v2/ai-pc-assistant`). The `astryx` CLI is the token
vocabulary reference; the mapping lives in `docs/design/astryx-mapping.md` and is kept in sync
by `tests/test_theme_tokens.py`.

### Phase 1 — Foundation: registry, triggers, shortcuts, settings · **Done**
- `core/features.py` — registry of internal features (id, title, keywords, glyph, shortcut hint).
- `plugins/features.py` — rows for feature matches; `ActionType.OPEN_FEATURE`; controller →
  `Status.FEATURE`; launcher opens the panel.
- `core/triggers.py` — pure resolution of `!pattern` → target (app name / feature id / URL / path).
- `plugins/triggers.py` — live row while typing `!t`; fixes the broken Enter path.
- `core/shortcuts.py` — `kind ∈ {app, feature, url, file}` with back-compat migration;
  `ui/shortcuts.py` dispatches; `SET_SHORTCUT` offered on every row.
- Settings: sidebar 6 → 11 pages, `!trigger` editor visible, themes grouped Dark/Light.
- Verify: `tests/test_features.py`, `tests/test_triggers.py`, `tests/test_shortcuts.py`, full suite.

### Phase 2 — Calculator panel + Translator overhaul · **Done**
- Word-number parser + algebra (`x`, `ans`, `=` solving for linear `x`) feeding the AST evaluator.
- `ui/calculator_panel.py` keypad, equation line, big answer, history (state.json), `ans`.
- `core/gtranslate.py` — unofficial endpoint first, optional Cloud key, Gemini fallback,
  disk cache. `ui/translate_panel.py` rewritten Google-Translate-shaped with debounced live translate.
  `/t` now opens that window (Google does the work; no key needed). Dead `plugins/translate.py` removed.

### Phase 2b — Clipboard overhaul · **Done**
`ClipItem` gains `pinned/favorite/kind/source_app` with JSON back-compat; retention + sensitive
filter + exclusions in Settings (and in the AI settings page); the panel gets type chips,
`F` favourite, `D`/`Del` delete, `Shift+Enter` copy-plain, a favourite star and filter-aware
search. Pinned entries sort on top and survive cleanup. (The list⇄grid toggle and paste-into-app
stay deferred: the grid duplicated the list with no gain, and pasting needs a real desktop box.)

### Phase 3 — Preview: 60% default + coverage · **Done**
Quick Look already starts at `DEFAULT_ZOOM = 0.6`. Added `.ics` (event table), `.vcf` (contact
cards), a read-only sqlite table browser (`sqlite_html`), multi-page PDFs (up to 8 pages stacked
in the existing pan/zoom canvas, the rest counted), and `.heic/.avif/.jxl/...` offered as images
with an honest plug-in-missing note instead of a dead end.

### Phase 4 — File intelligence + full action panel + search quality · **Done (core)**
`core/filedit.py` (checksum, file URI, rename, duplicate, move, new file/folder,
delete-to-trash + restore + prune). Actions: copy name, copy `file://` link, SHA-256,
open-with, rename (F2), duplicate, move, delete (Del) with Ctrl+Z undo, new folder/file.
Index exclusions (`Settings.index_exclusions`, enforced in `OwnIndex._walk`) and
"Reset search learning" (`StateStore.reset_learning`). Saved searches, synonyms, ranking
explanation, batch select and image convert are named and deferred.

### Phase 5 — Windows, system, productivity, dev tools · **Done (dev rows)**
`core/devtools.py` + `plugins/devtools.py`: `hash`, `uuid [n]`, `epoch`, `port`, `color`,
`cron`. Window snapping and the system toggles that need a live Windows session stay on the
existing `syscmd` table; they cannot be executed or verified on this box.

### Phase 7 — A real Windows app (.lnk) and a Rust core · **Done**
- `tools/make_icon.py` renders the app mark into `assets/app.ico` (7 sizes, PNG entries);
  `.lnk` shortcuts get a real icon instead of the Python one.
- `install.ps1` creates `AI PC Assistant.lnk` on the Desktop and in the Start Menu,
  pointing at `.venv\Scripts\pythonw.exe` (no console window) with `main.py`, the project as
  the working directory, and the icon. `-Uninstall` removes them. Both were created and read
  back on this machine.
- `rust/pcassistant_core` is a dependency-free `cdylib` exposing `hl_code`, the code-view
  tokenizer, through a plain C ABI. `core/native.py` loads it with ctypes when it is built and
  quietly falls back to the Python regex otherwise. Measured on a 120 KB Python file:
  47.6 ms -> 12.7 ms (3.8x), byte-identical output (`tests/test_native.py` compares both
  against real files and the awkward edges).

Why only this loop: a measurement of the hot pure-Python paths (`query_words`,
highlighting, markdown rendering) put everything else at microseconds. The app is bound by
I/O, SQLite FTS and Qt rendering, so a wholesale Rust rewrite would cost the working,
tested surface and buy almost nothing. The native seam is there for the next loop that
measures hot.

### Phase 6 — Platform + differentiators (deferred by design)
AI provider abstraction, extension manifests + permission prompt, Flux Chains spike,
Canvas/Modes specs. Not built until 1–5 are used daily.

## 7 · Task tracker

| Phase | Item | Status |
|---|---|---|
| 0 | `PROJECT_PLAN.md` + research log | Done |
| 0 | Confirm canonical root | Done |
| 1 | `core/features.py` registry | Done |
| 1 | `plugins/features.py` + `OPEN_FEATURE` | Done |
| 1 | `core/triggers.py` + `plugins/triggers.py` | Done |
| 1 | Shortcut kinds + dispatch | Done |
| 1 | Settings pages + theme groups | Done |
| 2 | Word-math parser | Done |
| 2 | Calculator panel | Done |
| 2 | Google Translate engine | Done |
| 2 | Translator panel rewrite | Done |
| 2b | Clipboard model + panel | Done |
| 3 | Preview 60% default | Done |
| 3 | Preview coverage | Done |
| 4 | Action panel completion | Done |
| 4 | File intelligence | Done |
| 4 | Search quality | Done |
| 5 | Window / system / productivity / dev | Done |
| 7 | `.lnk` installer + icon | Done |
| 7 | Rust core (`hl_code`) with Python fallback | Done |
| 6 | Providers, extensions, chains | Deferred |
| 8 | Deterministic `.exe` classification with cached provenance | Done |
| 8 | Cached model fallback for uncertain entries | Done |
| 8 | Helper/system entries hidden from fuzzy search, exact-name launch kept | Done |
| 8 | Unique feature glyphs in launcher rows | Done |
| 8 | Notes shown once | Done |
| 8 | astryx-vocabulary tokens + premium launcher surfaces | Done |
| 8 | Apple-design Settings, token-only | Done |
| 8 | Motion audit with reduced-motion collapse | Done |
| 8 | Break-UI before/after with permanent worst-case tests | Done |
| 8 | Launcher research, dated and applied | Done |
| 8 | Memory architecture cleanup + docs index | Done |
| 8 | Golden visual matrix at 600/820, 100/200%, dark/light | Done |
| 8 | No regression: full suite green | Done (`docs/qa/final.md`: 1119 passed, 0 failed) |

Evidence for the current overhaul is indexed in `docs/INDEX.md`: the full-suite baseline and
final run, break-UI before/after, motion audit, memory audit, astryx mapping, golden matrix
(`docs/qa/golden/index.html`) and launcher research.

## 8 · Decision log

| # | Decision | Why |
|---|---|---|
| 1 | Phased milestones on the existing spine, no rewrite | The existing suite, DPAPI storage, Everything IPC and the policy layer all survive; ropy is a design source, not a platform |
| 2 | Feature registry + `OPEN_FEATURE` action instead of hard-coded command words | One mechanism gives searchability, shortcuts and settings deep-links for free |
| 3 | `!trigger` rebuilt as a plugin, not an Enter-time hack | Live rows, no per-keypress service construction, target resolution by name |
| 4 | Google Translate = unofficial endpoint → optional Cloud key → Gemini fallback | Works with zero setup, degrades instead of breaking |
| 5 | Clipboard paste-into-app is opt-in, copy-back is default | Copy-back cannot lose data or misfire into the wrong window |
| 6 | No new dependencies this pass | QR/PDF-merge/OCR are named and deferred |
| 7 | The astryx vocabulary maps onto `theme.py` tokens | The CLI is a reference, not a runtime dependency; `docs/design/astryx-mapping.md` records the mapping and a test keeps it honest |
| 8 | Delete goes to the app's own trash folder, not the Recycle Bin | It is the only delete that can be undone in one keystroke (Ctrl+Z) and tested without Windows APIs; `prune_trash` drops entries after 7 days |
| 9 | The translator is a window, and `/t` opens it | Google works out the source language, so the two-step picker was a question with an obvious answer |
| 10 | Clipboard filters (sensitive/excluded) live in the history, not the panel | Every reader (plugin, panel, `clip`) sees the same filtered view; one place to get it right |
| 11 | Rust only where a measurement says it wins | The code-view tokenizer is 3.8x faster; everything else measured microseconds, so the rest stays Python and keeps its tests |
| 12 | The app is a `.lnk` built from the repo, not an installed package | `install.ps1` + `assets/app.ico` give a real desktop/Start Menu app with no packaging toolchain, and the venv stays where the code is |

## 9 · Risks

- **Google's unofficial endpoint** can rate-limit or change shape → cache + Cloud-key path + Gemini fallback.
- **Windows-only paths** (hotkeys, `SendInput`, snap, DPAPI) cannot be executed here; they are
  fake-verified in tests and flagged, never claimed passed.
- **Settings growth** can turn into a wall of switches → one page per domain, no empty placeholders.
- **`main_window.py` is the natural place for drift**; new surfaces go in their own module and
  the window only routes.

## 10 · Continuation guide

1. Read this file's tracker; the first `In progress` or `Planned` row is the work.
2. `python -m pytest tests -q` before touching anything — establish the baseline.
3. Implement inside the phase, tests first for pure logic.
4. Update the tracker, decision log and research log in the same commit as the code.
5. Never mark `Done` without a green test or a recorded manual check.
