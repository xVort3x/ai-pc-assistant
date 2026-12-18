# AI PC Assistant — launcher

A Windows 11 launcher in the spirit of Raycast / Fluent Search / Everything / PowerToys Run.
Press **Alt+Space** → type → **Enter**.

```
pip install -r requirements.txt
python main.py            # tray icon + Alt+Space
.venv\Scripts\python.exe -m pytest tests   # the full suite; nothing real is ever executed
```

The repo root holds only the essentials: `main.py`, `install.ps1`, `requirements.txt`,
`pyproject.toml`, `PROJECT_PLAN.md`, `README.md`. Everything else lives in `pcassistant/`,
`tests/`, `tools/`, `assets/`, `rust/` or `docs/` (indexed in `docs/INDEX.md`).

## Architecture

```
Result row ─► LaunchPolicy.decide() ─► Verdict ─► ActivationController ─► Launcher ─► Backend (OS)
                (pure, no side effects)             (asks UI to confirm)   (builds LaunchPlan)
```

| Layer | File | Job |
|---|---|---|
| Models | `core/models.py` | `Result`, `ActionType`, `Kind`, `Mode` |
| **Policy** | `core/launch_policy.py` | Pure function. Decides; never executes |
| **Launcher** | `core/launcher.py` | Runs what it is told. Blocks nothing (.py .exe .lnk .bat .cmd .ps1 all launch) |
| Controller | `core/controller.py` | Enter handler. Always returns an `Outcome`, so Enter can't silently do nothing |
| Router | `core/router.py` | Fans out to plugins, **stamps `source_plugin`**, merges, de-dupes |
| State | `core/state.py` | Pins, recents, usage counts (JSON, atomic write) |
| Plugins | `plugins/` | `calculator` `app_launcher` `recent_apps` `pinned_apps` `file_search` `web_search` |
| UI | `ui/` | Main window, painter-drawn rows, details panel (Ctrl+I), confirm dialog, tray, F9, open/close motion |

### Trust model (the "B+" rules)

Trust comes from **where a result came from**, stamped by the Router (a plugin can't grant itself trust), not from its extension.

| Level | Rule | Enter |
|---|---|---|
| 1 Trusted launchable | source ∈ `app_launcher`, `recent_apps`, `pinned_apps` | launch immediately |
| 2 Ordinary file | anything else, extension not executable | open normally, no warning |
| 3 Executable | extension in `EXECUTABLE_EXTS`, or a `shell:`/URI/UNC target from an untrusted source | **confirm → Run Anyway → execute** |

Extras:
- **Run as administrator** (Ctrl+Shift+Enter) always confirms, even for Level 1 apps.
- The dialog's **default button is Cancel**, so a stray Enter never runs anything.
- **No trust laundering:** only `LAUNCH_NOW` launches enter recents, so a confirmed `.exe` never becomes a trusted "recent app".
- `chrome.exe` via app search = Level 1; the same file via Files mode = Level 3.
- Non-http(s) URLs are denied outright.

### What's new in v2

| Feature | How to use it |
|---|---|
| **Quick actions** | `Ctrl+K` menu on a row: open, run as admin, **open file location** (`Ctrl+Shift+E`), **copy path** (`Ctrl+Shift+C`), pin, remove from recents |
| **System commands** | type `lock`, `sleep`, `restart`, `shutdown`, `sign out`, `empty recycle bin`, `dark mode`. Restart/shutdown/sign out/empty bin use the **same confirmation dialog** as Level 3 (Cancel is default) |
| **Conversions** | `5 km in miles`, `100 usd to kes`, `3pm EST in Nairobi`, `72 f to c`. Rates: open.er-api.com, cached 24 h on disk ("Rates by Exchange Rate API") |
| **Ask Gemini** | a question-shaped query shows an **Ask Gemini** row above the Google row; Enter streams the answer **inside the launcher** (Enter copies it, Esc goes back). Nothing is sent until you press Enter. Add your key in Settings (stored DPAPI-encrypted) or set `GEMINI_API_KEY` |
| **Natural-language file search** | `the invoice pdf I downloaded last week`, `photos from yesterday`, `docx bigger than 5 mb` become filtered searches |
| **File search** | four backends in one chain: the launcher's own FTS5 index, Everything (IPC), Raycast's recent-files index, Windows Search. The first with an answer wins, and a hit from any of them is folded into the own index |
| **Real Store icons** | read from each app's `AppxManifest.xml` |
| **Settings** | `Ctrl+,` or tray: hotkey, run at login, monitor, trusted sources, Gemini, Everything |
| **Multi-monitor** | opens on the screen under the mouse (or primary) |
| **Flat dark look + smooth motion** | matte panel, solid blue selection, gliding highlight, eased scrolling, and a Siri-style circle → bar → panel open/close animation |

### What's new in v3

| Feature | How to use it |
|---|---|
| **`/g` Gemini** | `/g how tall is ronaldo` (also `/ask`) always asks, even if it doesn't read like a question. `Enter` streams the answer inline, `Enter` again copies it, `Esc` goes back |
| **Grammar fixer** | `/fix i has a apple` (or `fix: ...`) returns corrected text; plain `/fix` fixes whatever is on your clipboard. Enter copies the fixed text. Sent only when you press Enter |
| **Open by description** | `open dewier 20k` finds the file; `open latest download`, `open latest word document`, `open downloads`, `open desktop`. The best match is pre-selected: **Enter opens it** (typing alone never launches anything; programs still ask first) |
| **Process killer** | `kill chrome` (or `kill` alone for the heaviest apps) lists running programs grouped by name; Enter shows the same confirmation dialog as Restart, then force-closes every process of that name. Core Windows processes are never offered or killable |
| **`x` multiplication** | `5 x 3`, `12x8`, `(2+3)x4` |
| **Your defaults** | `5 am utc` -> `8:00 AM` your time; bare `5 mi` -> km, `6 inches` -> cm, `3 gallons` -> litres, `10 lb` -> kg, `12 oz` -> g, `60 mph` -> km/h, `72 f` -> C; `100 usd` -> KES (home currency is in Settings). Add `to`/`in` to override |
| **Search inside files** | `/in invoice 2417`, `/in "exact phrase" *.txt in documents`, or `files containing budget`. Reads text/code/CSV/JSON and Word, PowerPoint, Excel files in Documents, Desktop and Downloads (time-boxed). PDFs are not searched |
| **Desktop tab** | on the Files page next to Home |
| **Ctrl+Q preview** | a standalone Quick Look window for images, PDF first page, formatted Word/Excel/PowerPoint documents, text and folder contents; follows the selection, `Esc` closes |

### What's new in v5

| Feature | How to use it |
|---|---|
| **The own index** | one SQLite FTS5 store at `%APPDATA%\PCAssistant\ownindex.db` fuses the three backends' strengths: Everything's exact whole-word matching, Windows Search's relevance ranking (the file name weighs six times the folder), and Raycast's habit of lifting what you actually open. It walks only the folder a search is scoped to, keeps the walk 30 s, and drops entries that left the disk |
| **Quick Look window** | `Space` or `Ctrl+Q` opens a separate, scrollable preview window with its own toolbar, zoom, Open and Close controls. It never steals focus, so ↑/↓ keep browsing |
| **Clipboard history** | copy normally, then press `Ctrl+Shift+V`, `Alt+V` or type `/c` (also `clip`) to search recent text; Enter copies it back. Stored locally in `%APPDATA%\PCAssistant\clipboard.json` |
| **Tab Quick AI** | press `Tab` on the Apps page to ask Gemini immediately (`Enter` asks, `Tab`/`Esc` closes) |
| **Inter typography** | the bundled `InterVariable.ttf` (SIL OFL) is used throughout, with Segoe UI as fallback |
| **Better scrolling** | eased wheel scrolling now actually moves the rows, with a gliding selection highlight |
| **Clean app icons** | Start Menu `.lnk` targets are resolved (with a dependency-free PowerShell fallback), so Windows' blue shortcut-arrow overlay is gone; unresolved shortcuts use a clean letter tile instead |
| **Keyboard cheat sheet** | `F1` opens a separate two-column "Keyboard shortcuts and tips" window; `F1`/`Esc` closes it |
| **Clickable details** | `Ctrl+I` shows real action rows (Open, Pin, Run as administrator, Copy path, …) — click any row to run it. Hovering any row (actions and information) highlights it |
| **Automatic conversions, both ways** | type a value and a unit with no target: `5mi` -> km, `5km` -> mi, `72f` -> °C, `22c` -> °F, `10kg` -> lb, `5gb` -> MB, and every other supported length, mass, volume, area, speed, time and data unit |

### What's new in v6

| Feature | How to use it |
|---|---|
| **Scrollable Quick Look** | the preview window is now a large 780×640 panel whose body fills the window: text and folders scroll in a real text view, images and PDFs pan in a scroll area, and zoom works on all of them. Wheel scrolling needs no focus, so ↑/↓ keep browsing |
| **`/c` clipboard** | type `/c` (or `/c report`) to search clipboard history, in addition to `clip` and `Ctrl+Shift+V` |
| **`Alt+V` clipboard** | opens the same history from anywhere in the launcher |
| **`/t` auto translator** | type `/t hola, ¿cómo estás?` — the language is detected locally and Enter translates it to English. Type English (`/t good morning`) and a language picker opens; choose a target and Enter translates into it. `/t` alone uses the clipboard |
| **Staggered row entrance** | rows fade/slide in after opening the launcher or switching between Apps and Files, instead of appearing all at once |
| **Animated toasts** | confirmations now glide up and fade in/out instead of popping |
| **Sliding side panels** | Details (`Ctrl+I`), Quick Look and Help (`F1`) settle into place with a short fade/slide |
| **Subtle sounds** | quiet synthesized cues for open, close, copy, launch, error, toggles and timer completion. Turn them off in Settings → General → “Play subtle sounds” |
| **Animated preview zoom** | the zoom buttons ease image and PDF size instead of jumping between steps; text zooms instantly but keeps your place |
| **Consistent preview interactions** | text and folder previews scroll smoothly and zoom with `Ctrl+wheel`; Markdown renders as a document with headings and lists; images and PDFs can be dragged to pan |
| **Formatted Office previews** | `.docx` opens on a paper-like page with the document's centered title, blue section headings, bold/italic runs, indentation, lists and tables; `.xlsx` renders as a real table and `.pptx` shows each slide with its title and bullets |
| **Menu motion** | the Actions (`Ctrl+K`) and language pickers fade/slide in, and their highlight glides as you arrow through the rows |
| **Selection follow-through** | Details and Quick Look content settle with a soft fade when you browse, and the side panels slide in once instead of re-animating on every arrow key |
| **Streaming caret** | a small blinking caret sits at the end of a Gemini answer while it is still arriving |
| **Reduced motion** | Settings → General → “Play animations” turns off panel slides, row reveals, toast fades and the streaming caret for a snappier, calmer feel |

### What's new in v7

| Feature | How to use it |
|---|---|
| **Gemini 3.6 Flash** | the default model is now `gemini-3.6-flash`; older default names upgrade automatically, and any model can still be typed in Settings |
| **Text snippets** | type `;eml`, `;sig`, `;date`, `;time` or `;dash` and press `Space`/`Tab` in the launcher. The value is inserted and copied. Edit triggers and values in Settings → Text snippets |
| **Snippets in every app** | with “Expand snippets in every app” on, typing a trigger in any Windows app replaces it with its value (low-level keyboard hook, skipped inside the launcher) |
| **App shortcuts** | press `Ctrl+Shift+S` on an app, or open Settings → App shortcuts, and assign a global hotkey. The app opens instantly without showing the launcher |
| **Alt+V from anywhere** | `Alt+V` is a real global hotkey that summons the launcher straight onto clipboard history; it can be rebound in Settings |
| **Quick Look app** | if the **QuickLook** app is installed (Store, MSI or portable), `Space`/`Ctrl+Q` now hands the file to it instead of the built-in window: the launcher talks to QuickLook's named pipe, starts the app if it isn't running, and floats the real preview window **on top of the launcher** — the launcher stays open, and arrowing down switches the preview to the next file. `Esc` closes it. Settings → General → "Preview files with" chooses *Quick Look app*, *Always use the Quick Look app* or *Built-in preview window* (the built-in window is also the automatic fallback when QuickLook is missing) |
| **Real app logos** | the icons are read from the program files themselves, so every app shows its own picture. Shortcuts whose target is gone (Control Panel, Run, File Explorer, an uninstalled app) fall back to the icon the shortcut points at — even a resource inside `imageres.dll` — and Store apps that keep their logo outside the package are found as well |
| **Separate confirmation** | “Run Anyway” is its own always-on-top window centred over the launcher, with a fade-in; Cancel stays the default |
| **Richer file previews** | OpenDocument (`.odt/.ods/.odp`), EPUB, RTF, archives, media, fonts, legacy Office files and unknown binaries all open as light paper documents with metadata, tables, hex and readable strings |
| **Fresh previews** | the built-in Quick Look window rebuilds the preview from disk every time it opens, so edited files show their new contents immediately |
| **More motion** | animated tab pills, a focus accent under the search field, fading footer hints and search-mode icons, plus the existing row/panel/toast motion |

### What's new in v8

| Feature | How to use it |
|---|---|
| **New logo & look** | the launcher mark (a tilted head with a round cut-out and a fan of strokes) is now drawn as a vector and used for the tray icon and the window. The whole palette follows it: near-black panels, a white-to-periwinkle accent, a soft blue selection bar |
| **Built for speed** | the entrance animation is down to 150 ms, the rows no longer fade in one by one, there is no typing debounce, the app-index timeout is 1 s instead of 3 s, and app icons are read ahead of time on a worker thread. Painting never waits for the disk: a row shows its letter tile instantly and the real logo swaps in a moment later. A keystroke now paints the results in ~20–30 ms |
| **Notes (Raycast style)** | `Ctrl+Shift+N` opens a blank scratchpad, or type `notes` to open the list. The window has a searchable list, a markdown editor with a preview, autosave, pin, copy and delete. Notes live in `%APPDATA%\\PCAssistant\\notes.json` |
| **Windows commands** | type `ipconfig`, `ping example.com`, `dir`, `taskkill`… and the command runs in a new console window. Read-only diagnostics run immediately; anything that could change the machine asks first. `run <anything>` runs an arbitrary command line |
| **Clipboard pictures** | copy an image and it is saved next to your settings: the clipboard view lists it and `Ctrl+Q` previews it (in QuickLook when installed) |

### What's new in v9

| Feature | How to use it |
|---|---|
| **Results as they arrive** | the fast plugins (apps, commands) are on screen in a millisecond; a slow one (a Windows Search lookup) fills in afterwards instead of holding everything back |
| **A faster file index** | the SQLite index keeps its connection open, pushes the filters into SQL and reads in small batches, so a search over hundreds of thousands of files is an order of magnitude quicker |
| **A faster matcher** | app names are prepared once and cached, and the expensive edit-distance check is skipped when it cannot possibly match |
| **Notes command palette** | type `>` in the Notes search box: create a note, a checklist, a daily journal, or start from a template (meeting notes, daily journal, todo list) |
| **A tidier Notes window** | the library is grouped by *Today* / *Yesterday*, there is an **All Notes / Favorites / List / Archive / Trash** sidebar, a **New Note** button, and **Duplicate** (`Ctrl+D`), **Pin note** (`Ctrl+P`), **Move to archive** (`Ctrl+Shift+A`) and **Delete** (`Del`)

#### The four file backends
The own index answers first, then Everything over its native IPC (no `es.exe` download), then
Raycast's recent-files index, then Windows Search. The first backend with an answer wins, so
search works with any combination of them installed — and a hit from a live backend is folded
into the own index, so the store grows towards what this machine actually holds. There is no
whole-disk directory scan anywhere: the own index only walks a folder when a search is scoped
to one, and keeps that walk for 30 seconds.

#### Content search with DigUp (`dig:`)
Separate from those name backends (and from `/text`, which is exact-words FTS over the own
index): type `dig: the clause about pets in the lease` to search **inside** files by meaning,
through [DigUp](https://github.com/ARahim3/DigUp)'s local embedding index — PDFs by page, photos
by what's in them, audio/video by the moment. Nothing starts until you type `dig:`; the helper
then stays warm for later queries. It mirrors the folders chosen inside DigUp itself, needs
DigUp installed once (its model and indexing are its own), and is switched off from
Settings → File search if unwanted. Details: `docs/digup-integration.md`.

### What's new in v10

| Feature | How to use it |
|---|---|
| **`/sh` — plain English to a command** | `/sh find all large mp4s in Downloads`. Gemini writes the PowerShell, you read it, and it goes through the same **Run Anyway** confirmation as every other command. Destructive commands are never offered |
| **Window switcher** | type `window` to list the open windows; Enter switches to the one you picked. Nothing is launched, so it is safe to do by accident |
| **Volume and audio devices** | `volume 60`, `volume up`, `volume down`, `mute`, and `audio` to list the output devices and pick another one. It uses the Windows Core Audio API directly, so there is no extra dependency |
| **Projects** | type `projects` to find the Git repositories and code folders on this machine; Enter opens the one you pick in VS Code (or a terminal) |
| **Base64, JSON and JWT** | `base64 <text>` encodes, `decode <text>` works out what a blob is, and bare base64, JSON or a token is offered on its own. Everything happens offline; the result is copied with Enter |
| **Browser history and bookmarks** | `history <words>` finds pages you visited, `bookmarks <words>` the ones you saved. It reads Chrome, Edge, Brave, Vivaldi and Firefox |
| **Full-text search** | `/text budget forecast` searches the *contents* of your documents, not just their names, using SQLite's FTS5 |
| **Snippet sync** | export your snippets and notes to a JSON bundle (put it in a synced folder) or to a private GitHub gist |
| **Your own plugins** | drop a Python file in `%APPDATA%\PCAssistant\plugins` and it is loaded at start-up. A broken plugin is reported, never fatal |
| **A type filter** | the **All Types** menu in the search bar shows only the results you want (apps, files, folders, commands, web, clipboard) |
| **Result groups** | a search is grouped into **Best Match**, **Apps**, **Files**, and so on, as in the reference |
| **Better translation** | the language detector now combines scripts, stop words and character trigrams: 30 out of 30 languages in the test set are identified correctly. The translation is shown side by side with the original |

### What's new in v11

| Feature | How to use it |
|---|---|
| **A compact floating launcher** | the launcher is now a small panel (600 px) that is only as tall as its results: a rounded search field with the mark, a rule and the text, then the results. **Idle, it is just the search bar** — no pinned, recent or suggested apps — and it grows the moment there is something to show. `Ctrl+Shift+M` (or the gear menu) switches to the full layout, which keeps the inline details column and the home view |
| **The reference's panels** | the rows are bigger and calmer: a 40 px icon, the name, what the row *is* underneath ("Application", "File Folder", or the folder a file sits in) and the chevron. A folder says what it is, a file says where it is |
| **A calculator card** | `25 * 4` shows a card with the calculator, the answer and the equation — plus **Copy result** (Ctrl C) and **Open in Calculator** (Ctrl Enter) |
| **File browsing in the field** | in Files mode the current folder is the field's text, and the rows are the reference's: a big folder icon, its name and its kind |
| **A clear button** | a small × at the end of the search field empties it in one click |
| **Files and folders in the main search** | typing in the main search finds apps *and* files and folders, straight from Everything's live index (usually under 30 ms). The apps are on screen first; the files fill in behind them |
| **Every file type** | the **All Types** menu gained a **File types** section: PDF, Word, Excel, PowerPoint, Text, Images, Video, Audio, Archives, Installers and Code. Pick one and only those files are shown |
| **Everything is the file backend** | the launcher talks to Everything over its native IPC (no `es.exe` needed). The built-in SQLite index and the folder walker stay as the automatic fallbacks |
| **A floating Notes window** | `Ctrl+Shift+N` opens Notes as a panel that stays above the app you are working in: drag it anywhere, resize it, and it reopens exactly where you left it |
| **The footer is gone** | the shortcuts now sit on the highlighted row itself, as in the reference. Settings, the type filter, reindexing and the cheat sheet live in the gear menu |
| **Big pictures in the clipboard** | a copied picture is shown as a large card (380×220), so a screenshot can be picked out of a long history at a glance; text entries stay compact rows |

#### Your own plugins
A plugin is a Python file in `%APPDATA%\PCAssistant\plugins`. Give it a `name`, a `search`
method and (optionally) a `home` method:

```python
from pcassistant.core.models import ActionType, Kind, Result

class GreetPlugin:
    name = "greet"
    modes = frozenset()                      # empty: it only answers a search

    def search(self, query, ctx):
        if not query.startswith("hi"):
            return []
        return [Result(f"Hello, {query[2:].strip()}", Kind.INFO, ActionType.NOTHING, "hi")]
```

The launcher stamps every row with the plugin's name, so a plugin can never claim to be a
trusted source. A plugin that raises is reported and skipped; the launcher still starts.

### What's new in v12

| Feature | How to use it |
|---|---|
| **A bigger, fresher file index** | the index now sweeps your user profile (Downloads, Documents, Desktop, Pictures, Music, Videos, OneDrive, and the usual Projects/Code/src/dev/work folders when they exist), skipping junk like `node_modules` and `.git`. It catches up on changes every 3 minutes in the background instead of waiting for Ctrl+R. Settings → File search shows the new **Index the whole user profile** switch, an **Extra folders** list (one per line) and the live count and last-build time |
| **Search that learns what you open** | the more often and the more recently you open an app, file or folder, the higher it ranks — apps and files alike. Nothing to configure |
| **Answers from inside documents** | when a name search finds almost nothing, the launcher quietly searches the text inside your documents (the same FTS5 index `/text` uses) and adds up to 8 matches, shown with a **Contains:** snippet |
| **A real browser-class preview** | the built-in preview now renders every document (Word, Excel, PowerPoint, Markdown, archives, e-mail, EPUB, OpenDocument, media info, fonts, hex, folders) in Qt WebEngine. JavaScript, network and file access are all off — an untrusted document can display itself but can't touch your machine. Images and the PDF first page stay on the fast native path, and **Quick Look app** is still one Settings toggle away |
| **Copy path on the preview toolbar** | next to **Open**, copies the full path of what you're previewing |
| **Notes are now in their own encrypted database** | notes moved from `notes.json` to `notes.db` (SQLite). Title and body are encrypted at rest with DPAPI — the same mechanism your Gemini key uses. On the first launch, your old notes are copied to `notes.json.bak-<timestamp>`, imported and verified; the original file is left untouched, so nothing can be lost. Flip it off in Settings → General → **Encrypt notes at rest (DPAPI)** if you keep notes elsewhere (search is substring in both modes) |
| **Notes, the way Raycast does it** | Today / Yesterday groups, a **Checklists** view in the sidebar, tappable checkboxes in the preview (tap `[ ]` to tick it, it saves itself), the command palette gains **Open today's note** (one page per day, always waiting for you) and **Empty Trash**, and the trash purges itself after 30 days |
| **Windows commands and settings** | type something like `disk management`, `services`, `device manager`, `vpn`, `antivirus`, `printers`… — about **75 Windows settings pages** (ms-settings deep links, opened without asking) and **15 admin consoles** (`.msc` opens directly; the `.exe` tools ask first, like every executable). Registry Editor is deliberately not offered |
| **Floating quick note** | `Ctrl+Shift+N` opens a compact, always-on-top scratchpad with the note you last had open. `+` or `Ctrl+N` starts a fresh one. `Ctrl+K` opens the action palette (*New Note · Browse Notes · Duplicate Note · Pin Note · Copy All · Delete Note · Open in Notes · Go Back / Go Forward*). `Ctrl+P` opens the note switcher — rows show title, "Opened … ago · N characters", the open note marked, pin/trash inline. `Esc` closes the dropdown, then the window. It autosaves like everything else |
| **One continuous dark band** | the launcher is a single Raycast-style strip: leading mark, rule, the search field ("Search for apps or commands…"), a folder toggle and *Quick AI* — no tabs, breadcrumb rows, All Types pill or Tab cap. Folder jumps and the All Types filter moved to the gear menu. The whole theme is a neutral grayscale dark, with no navy-blue tint — preview documents and settings included |
| **Drag and drop** | drag a file result out of the launcher onto Explorer or another app; drop a file onto the launcher window to open it. Dropping goes through the same launch policy as pressing Enter |
| **Snippets sync, notes stay home** | the "Sync snippets and notes" setting was dishonest — it silently discarded your notes on import. It now syncs snippets only |

#### Migrating from `notes.json`
Your first launch copies `notes.json` to `notes.json.bak-<timestamp>` next to it, imports everything into `notes.db`, and verifies the row count. The old file stays exactly where it is — delete it yourself whenever you're satisfied. Your old `.bak` is plain text; treat it like any other copy of your notes.

### Keys

Enter open · ↑/↓ move · Tab Quick AI (or move in Files mode) · Ctrl+K actions · Ctrl+Shift+V or Alt+V clipboard history ·
`/c` clipboard search · `/t` auto-translate · Ctrl+Shift+N floating quick note · `notes` opens Notes · Ctrl+Shift+S assign an app
shortcut · Ctrl+Shift+E file location · Ctrl+Shift+C copy path · Ctrl+D pin · Ctrl+I details · Ctrl+Shift+Enter run as admin ·
Ctrl+Shift+R remove from recents · Ctrl+R reindex · Ctrl+Shift+M compact/full window · Ctrl+Shift+T the All Types menu ·
Ctrl+Q preview (Quick Look when installed) · Ctrl+, settings · F1 shortcuts and tips · Ctrl+F or folder button = Files mode ·
Esc clear / back / close.
Snippets: type a trigger and press Space or Tab. Commands: type `ipconfig` and press Enter.
In Notes: `>` opens the command palette · Ctrl+N new note · Ctrl+P pin · Ctrl+D duplicate · Ctrl+Shift+A archive · Del delete.
Quick note: Ctrl+K action palette · Ctrl+P note switcher · Ctrl+[ / Ctrl+] back/forward · Esc closes the dropdown, then the window.
New commands: `/sh <request>` writes a command · `window` switches to an open window · `volume 60` / `mute` / `audio`
change the sound · `projects` opens a code folder · `base64` / `decode` format text · `history` / `bookmarks` search the
browser · `/text <words>` searches inside documents.

## Testing

`tests/helpers.FakeBackend` records `startfile` / `run` / `runas` / `open_url` calls. Policy is table-tested
(about 70 cases including `a.txt.exe`, `evil.exe.` , `SETUP.EXE`, spoofed `source_plugin`, `ms-msdt:`),
launch plans are tested per file type, and the offscreen UI tests drive real key presses.

The full suite is **1119 tests** (`.venv\Scripts\python.exe -m pytest tests`, all passing). The final
run and evidence map are in `docs/qa/final.md`; the golden visual matrix (600/820 px, 100%/200%,
midnight/light, results/settings, plus motion off) is in `docs/qa/golden/index.html` and regenerates
with `.venv\Scripts\python.exe tools\capture_launcher.py`.

## Install it as an app (.lnk)

```powershell
powershell -ExecutionPolicy Bypass -File install.ps1            # Desktop + Start Menu shortcuts
powershell -ExecutionPolicy Bypass -File install.ps1 -Uninstall  # remove them
```

The shortcut runs `.venv\Scripts\pythonw.exe main.py` (no console window) with the icon in
`assets/app.ico`; regenerate the icon with `.venv\Scripts\python.exe tools\make_icon.py`.

## The Rust core (optional)

The code-view tokenizer has a Rust implementation in `rust/pcassistant_core`, loaded through
ctypes when it is built:

```powershell
cargo build --release --manifest-path rust/pcassistant_core/Cargo.toml
```

Without it the pure-Python path runs unchanged (same output, 3.8x slower on a 120 KB file).

## Known limitations (not yet verified on a real Windows 11 box)

- Developed with Qt offscreen. Windows-only parts are written to spec but **need a first run on your PC**:
  `RegisterHotKey`, `ShellExecuteW runas`, DPAPI, shortcut target resolution, Run-at-login.
- Process killer, content search, preview and legacy Everything calls are verified with fakes only; first Windows run may need fixes.
- The default Gemini model name (`gemini-3.6-flash`) is editable in Settings if Google renames it.
- The launcher now runs on **Python 3.15** (`pip install PySide6 tzdata`); the project venv in `.venv` is created with `py -3.15 -m venv .venv`.
- Natural-language search is rule-based (no AI call), so very unusual phrasing falls back to a plain name search.
- Windows may refuse focus when the hotkey is pressed over a fullscreen app.

## Roadmap

1.1 core stamping ✔ · 1.2 policy ✔ · 1.3 launcher + plans ✔ · 1.4 confirm dialog + Enter wiring ✔ · 1.5 pinned/recent hygiene ✔
v2: quick actions, system commands, conversions, Ask Gemini, NL + Everything search, MSIX icons, settings, flat dark UI ✔
Next: first Windows run + fixes, then more AI plugins (grammar fixer, study search).
