"""Client for DigUp (https://github.com/ARahim3/DigUp), the local semantic file search.

DigUp has no HTTP API. Its Windows app is a Tauri shell around a Swift helper
(`digup.exe`, installed beside `DigUp.exe` in `helper\\`) whose long-lived
`search-service` mode speaks JSON lines: one request per line on stdin, one reply
per line on stdout carrying the request `id`; lines without an id are events.
That is the interface DigUp's own shell uses (`shell/src-tauri/src/helper.rs`),
so this client mirrors it: spawn lazily on first use, keep the process warm
(encoder loaded, index open), correlate replies by id, respawn after it dies.

The one-shot `digup search --json` CLI exists but cold-starts the query encoder
on every call, which is seconds per keystroke; the service answers in tens of
milliseconds once warm. Indexing is entirely DigUp's own (`index-service` in
its app): this module never writes the index, it only searches it.

Folder filtering happens inside the service: a hit passes only when it sits
under one of the roots given at spawn (minus the skipped folders/types), so the
roots must be DigUp's own chosen folders — read back from its settings file —
or every search silently returns nothing. See `own_settings()`.
"""
from __future__ import annotations

import json
import logging
import os
import shutil
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path

log = logging.getLogger(__name__)
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


class DigUpError(RuntimeError):
    pass


class DigUpNotFound(DigUpError):
    """No digup helper on this machine (or the configured path is wrong)."""


class DigUpTimeout(DigUpError):
    """The helper didn't answer in time — usually its first encoder load."""


@dataclass(frozen=True)
class DigUpHit:
    path: str
    kind: str = ""            # pdf | doc | image | screenshot | audio | video | code
    segment: str = ""         # page | chunk | frame | audio | lines | cells | ocr | ...
    segment_id: int = 0
    score: float = 0.0        # fused rank score, ordering only (not a probability)
    z: float | None = None
    cosine: float | None = None
    excerpt: str = ""
    loc: float | None = None        # page number / seconds / part / first line
    loc_end: float | None = None
    size: int = 0
    modified: float = 0.0


def hit_from_dict(d: dict) -> DigUpHit:
    """One hit as `digup search --json` / the search-service prints it (`hitFields`)."""
    def num(key):
        v = d.get(key)
        return float(v) if isinstance(v, (int, float)) else None

    return DigUpHit(
        path=str(d.get("path") or ""),
        kind=str(d.get("kind") or ""),
        segment=str(d.get("segment") or ""),
        segment_id=int(d.get("segment_id") or 0),
        score=float(d.get("score") or 0.0),
        z=num("z"), cosine=num("cosine"),
        excerpt=str(d.get("excerpt") or ""),
        loc=num("loc"), loc_end=num("loc_end"),
        size=int(d.get("size") or 0),
        modified=float(d.get("modified") or 0.0),
    )


# ----------------------------------------------------------------- discovery
def find_digup(configured: str = "") -> str | None:
    """Locate the `digup` helper: configured path, PATH, then DigUp's install folders.

    Mirrors `find_es` in everything.py. The Windows installer is per-user (NSIS
    currentUser), so the helper sits under %LOCALAPPDATA%\\Programs\\DigUp\\helper
    (Tauri's default) or %LOCALAPPDATA%\\DigUp\\helper.
    """
    cands: list[str] = [configured] if configured else []
    which = shutil.which("digup.exe") or shutil.which("digup")
    if which:
        # A PATH pointing at DigUp's install root finds the GUI shell (DigUp.exe),
        # which speaks no protocol; the helper beside it is helper\digup.exe.
        sibling = Path(which).parent / "helper" / "digup.exe"
        if Path(which).parent.name.casefold() != "helper" and sibling.is_file():
            which = str(sibling)
        cands.append(which)
    for env in ("LOCALAPPDATA", "ProgramFiles", "ProgramFiles(x86)"):
        base = os.environ.get(env)
        if base:
            sub = "Programs" if env == "LOCALAPPDATA" else ""
            cands += [os.path.join(base, sub, "DigUp", "helper", "digup.exe") if sub
                      else os.path.join(base, "DigUp", "helper", "digup.exe"),
                      os.path.join(base, "DigUp", "helper", "digup.exe")]
    if sys.platform == "darwin":
        cands.append("/Applications/DigUp.app/Contents/MacOS/digup")
    elif sys.platform.startswith("linux"):
        cands += ["/usr/bin/digup", str(Path.home() / ".local/share/digup/digup")]
    return next((c for c in cands if c and os.path.isfile(c)), None)


def default_index_dir() -> Path:
    """DigUp's index folder (`AppPaths.defaultIndex`): %LOCALAPPDATA%\\DigUp\\index on Windows."""
    if sys.platform == "win32":
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData/Local")
        return base / "DigUp" / "index"
    if sys.platform == "darwin":
        return Path.home() / "Library/Application Support/DigUp/index.noindex"
    base = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share")
    return base / "digup" / "index"


def own_settings_path() -> Path:
    """DigUp shell's settings file (Tauri app_config_dir for com.abdurrahim.DigUp)."""
    if sys.platform == "win32":
        base = Path(os.environ.get("APPDATA") or Path.home() / "AppData/Roaming")
    elif sys.platform == "darwin":
        base = Path.home() / "Library/Application Support"
    else:
        base = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    return base / "com.abdurrahim.DigUp" / "settings.json"


def own_settings(path: Path | None = None) -> dict:
    """The folders/skips DigUp itself was configured with, or {} when unreadable.

    Keys follow the shell's serde struct (camelCase): folders, skipped,
    skipTypes, codeFolders, codeSkipped.
    """
    try:
        raw = json.loads((path or own_settings_path()).read_text(encoding="utf-8"))
    except Exception:
        return {}
    if not isinstance(raw, dict):
        return {}
    def strs(key):
        v = raw.get(key)
        return [str(x) for x in v if str(x).strip()] if isinstance(v, list) else []
    return {"folders": strs("folders"), "skipped": strs("skipped"),
            "skip_types": strs("skipTypes"), "code_folders": strs("codeFolders"),
            "code_skipped": strs("codeSkipped")}


# ------------------------------------------------------------------- client
class DigUpClient:
    """One warm `digup search-service` process, respawned when it dies.

    Replies are matched to requests by id on a reader thread, so a caller can
    give up after its own timeout (the launcher's router deadline) while the
    helper keeps warming up in the background for the next keystroke.
    """

    def __init__(self, exe: str, roots: list[str], skipped: list[str] | None = None,
                 skip_types: list[str] | None = None, code_roots: list[str] | None = None,
                 code_skipped: list[str] | None = None, index_dir: str = "",
                 popen=subprocess.Popen):
        self.exe = exe
        self.roots = list(roots)
        self.skipped = list(skipped or [])
        self.skip_types = list(skip_types or [])
        self.code_roots = list(code_roots or [])
        self.code_skipped = list(code_skipped or [])
        self.index_dir = index_dir
        self._popen = popen
        self._proc: subprocess.Popen | None = None
        self._lock = threading.Lock()          # spawn + stdin writes
        self._pending: dict[int, tuple[threading.Event, dict]] = {}   # current process's replies
        self._pending_lock = threading.Lock()
        self._next_id = 0
        self._encoder_state = "stopped"
        if not exe or not os.path.isfile(exe):
            raise DigUpNotFound(f"DigUp's helper isn't at {exe or '(no path)'}. "
                                "Install DigUp from digup.arahim.dev, or set its path in Settings.")

    # ------------------------------------------------------------ lifecycle
    def _args(self) -> list[str]:
        a = [self.exe, "search-service"]
        if self.index_dir:
            a += ["--index", self.index_dir]
        for s in self.skipped:
            a += ["--exclude", s]
        if self.skip_types:
            a += ["--exclude-ext", ",".join(self.skip_types)]
        for r in self.code_roots:
            a += ["--code-root", r]
        for s in self.code_skipped:
            a += ["--code-exclude", s]
        a += self.roots
        return a

    def _ensure(self) -> subprocess.Popen:
        with self._lock:
            if self._proc is not None and self._proc.poll() is None:
                return self._proc
            try:
                proc = self._popen(self._args(), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                   stderr=subprocess.DEVNULL, text=True, encoding="utf-8",
                                   errors="replace", creationflags=NO_WINDOW)
            except OSError as e:
                raise DigUpNotFound(f"DigUp's helper couldn't start ({e}). "
                                    "Install DigUp from digup.arahim.dev, or set its path in Settings.")
            self._proc = proc
            pending: dict[int, tuple[threading.Event, dict]] = {}
            with self._pending_lock:
                self._pending = pending        # this generation's replies; the old reader keeps its own dict
            threading.Thread(target=self._read_loop, args=(proc, pending), daemon=True,
                             name="digup-search-service").start()
            log.debug("digup search-service started: %s", self._args())
            return proc

    def _read_loop(self, proc: subprocess.Popen, pending: dict) -> None:
        try:
            assert proc.stdout is not None
            for line in proc.stdout:
                try:
                    msg = json.loads(line)
                except (ValueError, TypeError):
                    continue
                if not isinstance(msg, dict):
                    continue
                rid = msg.get("id")
                if rid is None:                       # an event (encoder ready, exit, ...)
                    if msg.get("event") == "encoder":
                        self._encoder_state = str(msg.get("state") or self._encoder_state)
                    continue
                with self._pending_lock:
                    entry = pending.pop(rid, None)
                if entry is not None:
                    entry[1].update(msg)
                    entry[0].set()
        except (OSError, ValueError):
            pass
        finally:
            # The helper is gone: fail its outstanding requests; the next ask respawns it.
            with self._pending_lock:
                stranded = list(pending.values())
                pending.clear()
            for event, box in stranded:
                box.update({"ok": False, "error": "DigUp's helper stopped"})
                event.set()
            with self._lock:
                if self._proc is proc:
                    self._proc = None

    def _ask(self, request: dict, timeout: float) -> dict:
        proc = self._ensure()
        with self._lock:
            if self._proc is not proc:         # died and was/respawns between ensure and write
                raise DigUpError("DigUp's helper restarted; search again")
            self._next_id += 1
            rid = self._next_id
            event, box = threading.Event(), {"id": rid}
            with self._pending_lock:
                self._pending[rid] = (event, box)
            request = {"id": rid, **request}
            try:
                assert proc.stdin is not None
                proc.stdin.write(json.dumps(request) + "\n")
                proc.stdin.flush()
            except (OSError, ValueError) as e:
                with self._pending_lock:
                    self._pending.pop(rid, None)
                self._proc = None
                raise DigUpError(f"DigUp's helper isn't answering: {e}")
        if not event.wait(timeout):
            with self._pending_lock:
                self._pending.pop(rid, None)
            raise DigUpTimeout("DigUp didn't answer in time (it may still be loading its model)")
        if box.get("ok") is False:
            raise DigUpError(str(box.get("error") or "DigUp's helper failed"))
        return box

    # ------------------------------------------------------------------ ops
    def search(self, query: str, limit: int = 20, code: bool = False,
               timeout: float = 0.85) -> tuple[list[DigUpHit], bool]:
        """(hits, meaning) — meaning False when only keyword search answered."""
        reply = self._ask({"op": "search", "q": query, "code": code, "limit": limit}, timeout)
        hits = [hit_from_dict(h) for h in reply.get("hits") or [] if isinstance(h, dict)]
        return hits, bool(reply.get("meaning"))

    def status(self, timeout: float = 3.0) -> dict:
        return self._ask({"op": "status"}, timeout)

    def reload(self, timeout: float = 2.0) -> None:
        """Pick up whatever DigUp's indexer changed since we spawned. Best effort."""
        try:
            if self._proc is not None and self._proc.poll() is None:
                self._ask({"op": "reload"}, timeout)
        except Exception:
            log.debug("digup reload failed", exc_info=True)

    def close(self) -> None:
        with self._lock:
            proc, self._proc = self._proc, None
        if proc is None:
            return
        try:
            if proc.stdin is not None:
                proc.stdin.write(json.dumps({"id": 0, "op": "quit"}) + "\n")
                proc.stdin.flush()
            proc.wait(timeout=2)
        except Exception:
            try:
                proc.terminate()
            except Exception:
                pass
