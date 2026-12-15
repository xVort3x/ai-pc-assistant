# Raycast-derived features for the launcher

Date: 2026-11-18
Status: implemented (Search, Preview, Notes, plus Phase 4 added mid-build: Windows commands & settings)

User decisions at the gate (they diverged from the assistant's recommendations in two places,
and their calls were taken): Preview uses Qt WebEngine (not built-in QTextBrowser), Notes are
a full Raycast visual clone (not behaviors-in-theme), build order Search → Preview → Notes.

## Intent & why
The user wants the three Raycast capabilities they use daily — fast file/app
finding, a real preview, and Raycast Notes — as native features of their
personal launcher, reimplemented from what the static study of Raycast
2.12.1.0 shows (no code or assets copied; not for sale).

## Scope of study (what we learned, and what we do NOT do)
- Raycast Windows = .NET 8 shell + WebView2 UI + Node/Rust backend.
- File index "MiniDex v6": USN change journal + custom inverted index,
  ~57,600 entries, ~18 s full build. Raycast state DBs are encrypted at rest
  and undocumented.
- Therefore: reimplement the *approach* in SQLite/PySide6. No reading of
  Raycast's databases, no binary reuse, no USN/MFT native work.

## Anti-goals
- No data loss, ever — notes migration is backup-first, verify-then-cut-over,
  and never deletes the legacy file.
- No new runtime dependencies beyond PySide6 (+tzdata, pytest).
- No launcher startup slowdown; background builds only.
- No remote content, no JavaScript in preview pages (untrusted Office/PDF).

## Phase 1 — Search (files + apps, frecency)
- `core/fileindex.py` (`NativeIndex`, same public interface):
  - Coverage expands from 6 known folders to a profile sweep:
    Desktop, Documents, Downloads, Pictures, Music, Videos, OneDrive\*, plus
    existing dev roots (Projects/Code/src/dev/work) and Settings custom roots.
    Prune AppData, $Recycle.Bin, .git, node_modules, .venv/venv, dist, build,
    __pycache__, caches, WindowsApps. Cap MAX_ITEMS (400k) — log truncation.
  - Incremental: delta walk skipping subtrees whose stored dir mtime is
    unchanged (dir mtimes stored in `meta`); invoked every ~3 min from the
    background; full rebuild remains manual (Ctrl+R).
  - Frecency: new table `frecency(target TEXT PRIMARY KEY, kind TEXT, opens INTEGER, last_open REAL)`.
    Every open (Enter launch, file open, folder open) upserts it. Score blends
    at the Router (after backend merge + dedupe): apps and files both.
  - Path/content boost: tokens scored against `parent`; plus FTS5
    `fulltext.db` matches appended (capped ~8, ~150 ms budget) only when the
    name pass is thin (<8 rows). `/text` stays the explicit full-text command.
  - Settings: custom roots editor, sweep toggle, live count + last build.
- Everything (core/everything.py) stays the optional accelerator; SQLite index
  is the fallback and always the ranking base.
- Router: frecency boost applied once, post-dedup. Apps (exe path) and files
  (full path) key the same table.
- New settings keys: `index_sweep_profile` (default on), `index_roots` (list).
- Migration: `PRAGMA user_version`; fresh installs get the new schema,
  existing DBs get `frecency` added + backfill `kind` from is_dir.

## Phase 2 — Preview (Qt WebEngine, styled documents)
- `ui/preview_panel.py` renders doc kinds via `ui/preview_web.py`
  (`QWebEngineView`) with an inlined paper-style CSS, replacing QTextBrowser
  for: md/html/csv/tsv/json/xml/srt/code/email/ipynb, docx/xlsx/pptx (and ODF),
  EPUB, RTF, archives, media-meta, font-meta, binary hex, folder listing.
- Images and PDF first page stay native (QImageReader / QPdfDocument).
- Untrusted content: `JavaScriptEnabled=False`, remote+local file access off,
  CSP meta in every generated page (`default-src 'none'; style-src 'unsafe-inline'`).
- Raycast-style metadata strip (Kind · Size · Modified · Path, click-to-copy)
  + quick actions in the preview header/toolbar (Reveal, Copy path, Open with).
- `preview_backend=auto|quicklook|builtin` setting becomes `auto|quicklook|webengine` (builtin = webengine now).
- Tests: docpreview renderers stay pure (unchanged); WebEngine view gets a
  skip-if-unavailable smoke test; panel logic refactored to inject the loader.

## Phase 3 — Notes (full Raycast Notes visual clone)
- Storage: new SQLite `notes.db`:
  `notes(id TEXT PK, title TEXT, body TEXT, created REAL, updated REAL,
  pinned INTEGER, archived INTEGER, trashed INTEGER, trashed_at REAL)`
  + `meta(key,value)` + `PRAGMA user_version` migrations. WAL.
- Migration `migrate_v1()` (NoteStore facade, same API): copy
  notes.json → notes.json.bak-<ts>; parse legacy (dict `{"notes":[...]}` or
  bare list); bulk insert; verify row count vs source; never delete or rewrite
  the legacy file; leave it next to the new DB and report on screen.
- Encryption at rest (setting `notes_encrypt`, default ON): title+body
  DPAPI-encrypted per field (same crypt32 mechanism as the Gemini key).
  Consequence (documented): no FTS over ciphertext; search decrypts in memory
  (parity with today's substring search). Plaintext `.bak` is NOT created in
  encrypted mode — backup written with the same per-field encryption.
- UI rebuild, Raycast-faithful (own implementation, no Raycast assets):
  floating frameless window; icon sidebar (All Notes / Favorites / Checklists /
  Archive / Trash); Today / Yesterday / date grouping; large semibold title +
  markdown body; live preview with tappable checkboxes (`todo:<line>` anchors
  toggle and save); command palette (`>`): New Note, New Checklist, Daily
  Journal, Duplicate, Pin, Archive, Move to Trash, Empty Trash; trash
  auto-purge after 30 days; keys Ctrl+N / Ctrl+P / Ctrl+D / Ctrl+W;
  existing geometry/float persistence kept; `OPEN_NOTES` deep-links survive.
- Dead "Sync snippets and notes" path removed (snippets sync kept; the notes
  half was silently discarded). README updated accordingly.
- Tests: NoteStore on SQLite (search/view/CRUD/pin/duplicate/flag/delete),
  migration from dict + bare-list fixtures, backup creation, verify-after-import,
  encryption roundtrip, 30-day purge, notes_panel smoke tests.

## Suggested changes beyond parity (adopted)
1. Frecency records every open (launch, file, folder), not just launches.
2. Content boost is capped/time-boxed — never slows a normal query.
3. Settings honesty: index roots, last build, entry count visible.
4. Daily journal command.
5. Tappable checkboxes in notes preview.
6. Dead notes-sync removed.

## Order & gates
Phase 1 (Search) → Phase 2 (Preview) → Phase 3 (Notes) → Phase 4 (added mid-build by request:
Windows commands & settings, studied with @reverse-engineering from the Raycast install).
Each phase: tests green (`.venv\Scripts\python -m pytest`) before moving on;
no phase blocked on another; README "What's new in v12" at the end.

## Phase 4 — Windows commands & settings (added 2026-11-18)
What the study found: Raycast for Windows ships essentially no built-in Windows-settings
catalogue — the whole bundle references only 6 `ms-settings:` URIs (wifi, bluetooth, sound,
location, apps features, search). The launcher already had a small `intents` table with 19
deep links and safe system commands; this phase expands it to near-complete coverage, built
from Microsoft's public `ms-settings:` contract — nothing was read out of Raycast's stores.

- `core/windows_catalog.py` — ~75 settings pages (`open_uri` / `ms-settings:`, opened without
  asking, as trusted URIs already are) and 15 admin consoles (`launch`; `.msc` opens like an
  ordinary file, the `.exe` tools confirm). Registry Editor deliberately excluded.
- `core/intents.py` — merges the catalogue into the existing intent pipeline (matching,
  ranking, badges: "Settings" / "System tool", Kind.COMMAND).
- No trust-model change. Opening a settings page is PASSTHROUGH; `.msc` is Ordinary (OPEN);
  the four `.exe` tools CONFIRM like every executable from an untrusted source.

## Deviations taken during the build (spec still true, implementation simpler)
- Frecency reuses the existing `uses` map in `state.json` (count + last-used per row id)
  instead of a new SQLite `frecency` table — same data, no migration risk, one ranking path.
- `preview_backend="builtin"` is renamed to `"webengine"`; old settings upgrade automatically.
- Notes sync was removed outright (it silently dropped notes on import) rather than repaired.
- Notes migration leaves the legacy `.bak` plain — it is announced in the README, not deleted.
- The WebEngine path has a graceful `QTextBrowser` fallback for builds without Qt WebEngine.

## Risks & mitigations
- Migration data loss → backup-first + verified import + original untouched.
- Profile-sweep build time → junk pruning, MAX_ITEMS cap, logged stats,
  background-only.
- WebEngine offscreen tests → skip-if-unavailable smoke test; renderers pure.
- Frecency double counting → applied once at Router post-dedup.
- Encrypted notes → no FTS (substring parity, documented); sync removed.

## Explicitly out of scope
USN journal / MFT indexer; MiniDex binary format; reading Raycast stores;
AI-semantic ranking; notes gist sync.
