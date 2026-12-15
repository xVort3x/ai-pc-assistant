# DigUp integration — content search in the launcher

Search inside your files by what's in them, from the launcher: type **`dig:`**
(or `content:`) followed by a description of the contents, and matching files
come back with a snippet of the match. Enter opens the file.

```
dig: the clause about pets in the lease     → lease.pdf · "Tenant may keep pets…" · page 4
dig: where they talk about sleep            → podcast.mp3 · at 12:03 (sound)
dig: code: retry a failed call with backoff → the function, in DigUp's code index
```

## Setup

1. Install [DigUp](https://github.com/ARahim3/DigUp) (Windows:
   `DigUp_x64-setup.exe` from its releases; per-user install, no admin). Open it
   once, let it download its model (~865 MB, one time, then fully on-device),
   and pick the folders to search there. DigUp owns indexing from then on —
   new/changed files become searchable seconds after they land.
2. In this launcher: **Settings → File search → "Search inside files with
   DigUp"** is on by default. If DigUp is installed the usual way it is found
   automatically; the status line under the checkbox says what was found.
3. Type `dig:` in the launcher and describe what's *inside* the file, in your
   own words or its exact words (invoice numbers work too — DigUp matches
   exact words as well as meaning).

Optional settings (same group, or `settings.json`):

| Setting | Meaning |
|---|---|
| `digup_enabled` | Master switch. Off: the plugin never answers, even for `dig:`. |
| `digup_path` | Path to DigUp's `digup.exe` helper. Blank = auto-detect (PATH, then the per-user install folders). |
| `digup_folders` | Folders to search, `;`-separated. Blank = mirror the folders chosen inside DigUp (recommended). |
| `digup_index` | DigUp's index folder. Blank = its default (`%LOCALAPPDATA%\DigUp\index`). |

## How it works

DigUp has no HTTP API. Its app is a shell around a helper process whose
long-lived `search-service` mode speaks JSON lines (one request per line in,
one id-correlated reply per line out) — the same interface DigUp's own search
panel uses. The launcher talks to that helper directly:

- **No startup cost.** Nothing spawns when the launcher starts or while you
  type ordinary queries. The helper starts on the first `dig:` query and stays
  warm (index open, encoder loaded) for later ones; it exits on its own after
  DigUp's idle timeout, and the next `dig:` query starts it again.
- **First search pays the load.** The first `dig:` query after a cold start
  can take a few seconds while the helper loads its model; the launcher shows
  "DigUp is starting…" for that one query and answers instantly after.
- **Folders mirror DigUp.** The service filters hits to the folders it was
  started with, so by default the launcher reads the folder/skip choices from
  DigUp's own settings file (`%APPDATA%\com.abdurrahim.DigUp\settings.json`)
  and passes them through. Change folders in DigUp and the launcher follows.
- **Indexing is DigUp's.** The launcher never writes DigUp's index and never
  re-implements embedding. When the launcher reindexes, it asks the warm
  helper to `reload` so new results appear without a restart.
- **Everything stays local.** The helper runs on your machine as your user;
  queries never leave it (DigUp itself only goes online to fetch its model
  once and, optionally, to check for updates).

### Why not the one-shot CLI?

`digup search … --json` exists, but it cold-starts the query encoder on every
call (~seconds) — unusable per keystroke and past the launcher's 1 s search
deadline. The service keeps the encoder warm and answers in tens of
milliseconds.

### Result rows

One row per file (DigUp's best-matching segment): file name, a one-line
snippet of the match, the `DigUp · <kind>` badge, and in the details pane the
full path, match text, and location (`page 4`, `at 12:03`, `part 2`, …).
Enter opens the file with its default app. If DigUp's semantic encoder is
unavailable the row is badged `· words only` — keyword matches still return.

`dig: code: …` searches DigUp's separate code index (only when code search
is switched on inside DigUp's own settings).

### When DigUp isn't there

The plugin fails soft, in the row itself: not installed → where to get it;
installed but nothing indexed yet → open DigUp once and pick folders; helper
failed → the error text, with a 30 s pause before it retries, so a broken
install can't slow down every keystroke. Other launcher features are
unaffected in all cases.

## Code map

| File | Role |
|---|---|
| `pcassistant/core/digup.py` | Helper discovery (`find_digup`, `find_es`-style), DigUp's own-settings reader, and `DigUpClient`: lazy spawn, JSON-lines reader thread, id-correlated requests with caller timeouts, respawn-on-death. |
| `pcassistant/plugins/digup_search.py` | The `dig:`/`content:` trigger, hit→row mapping (name, snippet, path, location, badge), graceful info rows, spawn-free `status()` for Settings. |
| `pcassistant/core/settings.py` | `digup_enabled`, `digup_path`, `digup_folders`, `digup_index` (+ sanitising). |
| `pcassistant/bootstrap.py` | Registers `DigUpPlugin` right after the file-search plugin. |
| `pcassistant/ui/settings_dialog.py` | File search group: enable checkbox, helper path, folders override, live status line. |
| `tests/test_digup.py` | Hit parsing, discovery, client protocol (against a fake helper implementing `search-service`), plugin behaviour incl. no-spawn-at-startup, bootstrap wiring. |

Architectural notes: the plugin is a new adapter behind the launcher's
existing `Plugin` seam (the deletion test passes — removing it changes nothing
else). It reuses DigUp's warm service instead of duplicating indexing, and it
never opens DigUp's SQLite index itself; the protocol, not the schema, is the
contract. Score: DigUp's fused rank is order-only, so rows are scored by rank
(100, 99, …) to top an explicitly-`dig:` query without pretending to be a
probability.

## Validation

- `tests/test_digup.py` (15 tests): the client against a fake helper that
  speaks the real `search-service` protocol — warm search, interleaved event
  lines, error replies, timeout-while-warming then recovery, missing binary;
  the plugin — no prefix ⇒ no spawn and no rows (startup cost zero), `dig:` /
  `content:` / `dig: code:` rows with snippet/path/location, same-file dedupe,
  words-only badge, info rows for off/empty/warming/missing; settings
  sanitising; bootstrap registration end-to-end through the router.
- Full launcher suite: run `python -m pytest tests/` (see repo README for the
  interpreter this machine uses).

**Not verified here:** a live DigUp install (none on the machine this was
built on). The protocol was taken from DigUp's Swift/Rust sources
(`Sources/digup/SearchService.swift`, `shell/src-tauri/src/helper.rs`) and
exercised via the fake helper; the remaining risk is a future protocol change
in DigUp, which would surface as a "DigUp: …" info row rather than a crash.
Opening a result uses the launcher's normal `OPEN_PATH` path (the file's
default app); opening a PDF *at* the matching page or media *at* the moment
is DigUp's own panel behaviour and is left as a follow-up.
