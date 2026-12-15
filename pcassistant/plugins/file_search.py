"""File search: browse a folder, search by name/glob/`dir:`, or ask in plain English.

Four backends, in order: the launcher's own FTS5 index (`core.ownindex`), voidtools Everything
(native IPC first, then `es.exe` when it happens to be installed), Raycast's local recent-files
index, and Windows Search (the SYSTEMINDEX the Windows 11 search flyout reads).  The first
backend with an answer wins, so search works whether the user runs Everything, Raycast, both, or
neither, and everything a live backend returns is folded into the own index — the store gets more
extensive the more the operator searches.  In Apps mode the plugin only speaks up when the query
reads like a file request.
"""
from __future__ import annotations

import logging
import os
import re
import time
from datetime import date, datetime
from typing import Callable

from ..core import raycast, winsearch
from ..core.everything import (EverythingClient, EverythingIPCClient, EverythingNotRunning,
                               Hit, find_es)
from ..core.filetypes import extension_of
from ..core.models import ActionType, Kind, Mode, Result, SearchContext
from ..core.nl_query import FileQuery, parse_file_query
from ..core.ownindex import OwnIndex
from ..core.plugin_api import Plugin
from ..core.settings import Settings
from ..core.text import fuzzy_score

log = logging.getLogger(__name__)
JUNK_FRAGMENTS = ("\\$recycle.bin\\", "\\node_modules\\", "\\.git\\", "\\__pycache__\\", "\\appdata\\local\\temp\\",
                  "\\appdata\\local\\packages\\", "\\windows\\winsxs\\", "\\windows\\servicing\\")
SECTION_PREFIX = "Files"
APPS_FILE_LIMIT = 12             # how many files/folders the main search adds below the apps


def _base(path: str) -> str:
    """Last path component, splitting on either separator so Windows paths behave the same everywhere."""
    return re.split(r"[\\/]", path.rstrip("\\/"))[-1]


def _parent(path: str) -> str:
    parts = re.split(r"([\\/])", path.rstrip("\\/"))
    return "".join(parts[:-2]) if len(parts) > 2 else ""


def _fmt_time(ts: float) -> str:
    return datetime.fromtimestamp(ts).strftime("%d/%m/%Y %H:%M")


def _type_label(name: str, is_dir: bool) -> str:
    if is_dir:
        return "Folder"
    ext = os.path.splitext(name)[1]
    return f"{ext[1:].upper()} file" if ext else "File"


def _folder_label(path: str) -> str:
    """A drive root reads as a disk, an ordinary folder as a folder."""
    text = path.strip()
    if len(text) == 3 and text[1] == ":" and text[2] in "\\/" and text[0].isalpha():
        return "Local Disk"
    return "File Folder"


def _is_junk(path: str, root: str) -> bool:
    low = path.lower().replace("/", "\\")
    if any(f in low for f in JUNK_FRAGMENTS):
        return not any(f in root.lower().replace("/", "\\") for f in JUNK_FRAGMENTS)
    return False


def _under(path: str, root: str) -> bool:
    """True when `path` sits inside `root` (an empty root means the whole machine)."""
    if not root:
        return True
    try:
        p = os.path.normcase(os.path.abspath(path))
        r = os.path.normcase(os.path.abspath(root)).rstrip("\\/")
    except (OSError, ValueError):
        return True
    return p == r or p.startswith(r + os.sep)


def _filter_hits(hits: list[Hit], fq: FileQuery) -> list[Hit]:
    """Apply the kind and extension filters to the hits as well.

    The filters go into the query too ("folder:", "ext:pdf"), but not every backend answers
    them the same way, so they are checked here too.
    """
    out: list[Hit] = []
    for h in hits:
        if fq.folders_only and not h.is_dir:
            continue
        if fq.files_only and h.is_dir:
            continue
        if fq.exts and extension_of(h.path) not in fq.exts:
            continue
        out.append(h)
    return out


def _apply_limits(hits: list[Hit], fq: FileQuery) -> list[Hit]:
    """Size and date filters for the backends that can't express them (Raycast, Windows Search)."""
    if fq.min_size is None and fq.max_size is None and not (fq.date_from or fq.date_to):
        return hits
    out: list[Hit] = []
    for h in hits:
        if fq.min_size is not None and h.size and h.size < fq.min_size:
            continue
        if fq.max_size is not None and h.size and h.size > fq.max_size:
            continue
        if (fq.date_from or fq.date_to) and h.mtime:
            when = datetime.fromtimestamp(h.mtime).date()
            if fq.date_from and when < fq.date_from:
                continue
            if fq.date_to and when > fq.date_to:
                continue
        out.append(h)
    return out


def _win_to_hit(h: winsearch.Hit) -> Hit:
    """Normalise a Windows Search row onto the Everything hit shape the ranking expects."""
    kind = (h.kind or "").casefold()
    is_dir = kind in ("file folder", "folder") or (not os.path.splitext(h.name)[1] and os.path.isdir(h.path))
    return Hit(h.path, is_dir, h.size, h.modified)


def _texts(fq: FileQuery) -> list[str]:
    """The plain text to hand a name index: the query words, or nothing when it is filters only."""
    text = " ".join(fq.terms).strip()
    return [text] if text else []


class FileSearchPlugin(Plugin):
    name = "file_search"
    modes = frozenset({Mode.APPS, Mode.FILES})

    def __init__(self, get_settings: Callable[[], Settings] = Settings, known_folders: dict[str, str] | None = None,
                 client_factory: Callable[[str, str], EverythingClient] = EverythingClient,
                 today: Callable[[], date] = date.today,
                 ipc_factory: Callable[..., EverythingIPCClient] | None = EverythingIPCClient,
                 raycast_search: Callable[..., list] | None = None,
                 windows_search: Callable[..., list] | None = None,
                 own_index: OwnIndex | None = None):
        self.get_settings = get_settings
        home = os.path.expanduser("~")
        self.known = known_folders or {k: os.path.join(home, k.capitalize()) for k in
                                       ("downloads", "documents", "desktop", "pictures", "music", "videos")}
        self._factory, self._today = client_factory, today
        self._raycast = raycast_search or raycast.search
        self._windows = windows_search or winsearch.search
        self._own_given = own_index
        self._own: OwnIndex | None = None
        self._own_count: tuple[float, int] = (0.0, 0)
        self._ipc_factory = ipc_factory
        self._ipc: EverythingIPCClient | None = None
        self._ipc_key: tuple | None = None
        self._ipc_dead_until = 0.0
        self._client: EverythingClient | None = None
        self._client_key: tuple | None = None
        self._down_reason = ""
        self._status_cache: tuple[float, tuple[bool, str]] | None = None
        self._hits_cache: dict[str, tuple[float, list[Hit]]] = {}
        self._cache_ttl = 1.2

    # ------------------------------------------------------------ Everything
    def _ipc_client(self) -> EverythingIPCClient | None:
        s = self.get_settings()
        if self._ipc_factory is None:
            return None
        key = (s.everything_instance,)
        if key != self._ipc_key:
            try:
                self._ipc = self._ipc_factory(instance=s.everything_instance)
            except Exception:
                self._ipc = None
            self._ipc_key = key
        return self._ipc

    def _everything(self) -> object | None:
        """The live Everything backend, preferring the native IPC client."""
        s = self.get_settings()
        if not s.everything_enabled:
            return None
        if time.monotonic() >= self._ipc_dead_until:
            ipc = self._ipc_client()
            if ipc is not None:
                try:
                    if ipc.available():
                        return ipc
                except Exception:
                    log.debug("Everything IPC availability check failed", exc_info=True)
        es = find_es(s.everything_path)
        if not es:
            self._down_reason = "Everything isn't running" if self._ipc_factory else "es.exe not found"
            return None
        key = (es, s.everything_instance)
        if key != self._client_key:
            self._client, self._client_key = self._factory(es, s.everything_instance), key
        return self._client

    def _mark_ipc_dead(self, client: object) -> None:
        """Remember that the IPC client just failed, so it isn't asked again for a while."""
        if client is not None and client is self._ipc:
            self._ipc_dead_until = time.monotonic() + 5.0

    # ------------------------------------------------------------ own index
    def _index(self) -> OwnIndex:
        """The fused store, built on first use so a service that never searches never writes."""
        if self._own is None:
            self._own = self._own_given or OwnIndex(
                exclude=list(getattr(self.get_settings(), "index_exclusions", []) or []))
        return self._own

    def _own_ready(self) -> bool:
        """Whether the own store holds anything yet (cached: this gates every keystroke)."""
        now = time.monotonic()
        if now < self._own_count[0]:
            return self._own_count[1] > 0
        try:
            n = self._index().count()
        except Exception:
            log.debug("own index unavailable", exc_info=True)
            n = 0
        self._own_count = (now + 10.0, n)
        return n > 0

    def note_open(self, path: str) -> None:
        """Raycast's habit: a file the operator opened ranks higher the next time."""
        try:
            self._index().note_open(path)
            self._own_count = (0.0, 0)
        except Exception:
            log.debug("own index usage bump failed", exc_info=True)

    def _own_hits(self, fq: FileQuery, root: str, limit: int) -> list[Hit]:
        idx = self._index()
        idx.ensure(root)                      # walk only when a real folder scopes the search
        hits = idx.search(" ".join(fq.terms), limit, root, fq.exts, fq.folders_only)
        return _apply_limits(hits, fq)

    def _fast_backend_available(self) -> bool:
        """Whether a name index answers at all, used to gate Apps mode."""
        return self._everything() is not None or raycast.available() or self._own_ready()

    def status(self) -> tuple[bool, str]:
        s = self.get_settings()
        now = time.monotonic()
        if self._status_cache and now < self._status_cache[0]:
            return self._status_cache[1]
        if not s.everything_enabled:
            result = (False, "Everything is off. Raycast and Windows Search are used instead.")
        else:
            c = self._everything()
            if c is None:
                result = (False, "Everything isn't available. Raycast and Windows Search are used instead.")
            else:
                problem = c.ping()
                if not problem:
                    label = getattr(c, "label", "Everything")
                    result = (True, f"Using {label}, live results")
                else:
                    result = (False, problem + " Raycast and Windows Search are used instead.")
        try:
            own = f"Own index: {self._index().count():,} files. "
        except Exception:
            own = ""
        result = (result[0], own + result[1])
        self._status_cache = (now + 5.0, result)
        return result

    # ------------------------------------------------------------ backends
    def _everything_hits(self, fq: FileQuery, root: str, limit: int) -> list[Hit]:
        client = self._everything()
        if client is None:
            return []
        try:
            hits = client.search(fq, root, limit)
            self._down_reason = ""
            if hits:
                return hits
        except EverythingNotRunning as e:
            self._down_reason = str(e)
            self._mark_ipc_dead(client)
        except Exception as e:                                   # any failure: fall through, never break search
            log.warning("Everything search failed (%s); using the next backend", e)
            self._mark_ipc_dead(client)
        # The IPC client can be unavailable while Everything itself is fine for es.exe.
        es_client = self._everything()
        if es_client is not None and es_client is not client:
            try:
                return es_client.search(fq, root, limit)
            except Exception as e:
                log.warning("Everything es.exe fallback failed (%s)", e)
                self._mark_ipc_dead(es_client)
        return []

    def _raycast_hits(self, fq: FileQuery, root: str, limit: int) -> list[Hit]:
        hits: list[Hit] = []
        seen: set[str] = set()
        for text in _texts(fq):
            try:
                rows = list((self._raycast or raycast.search)(text, limit))
            except Exception:
                log.debug("Raycast search failed", exc_info=True)
                continue
            for h in rows:
                if h.path not in seen and _under(h.path, root):
                    seen.add(h.path)
                    hits.append(h)
        return _apply_limits(hits, fq)

    def _windows_hits(self, fq: FileQuery, root: str, limit: int) -> list[Hit]:
        hits: list[Hit] = []
        seen: set[str] = set()
        for text in _texts(fq):
            try:
                rows = (self._windows or winsearch.search)(text, limit)
            except Exception:
                log.debug("Windows Search failed", exc_info=True)
                continue
            for h in rows:
                if h.path not in seen and _under(h.path, root):
                    seen.add(h.path)
                    hits.append(_win_to_hit(h))
        return _apply_limits(hits, fq)

    # ------------------------------------------------------------ search
    def search(self, query: str, ctx: SearchContext) -> list[Result]:
        files_mode = ctx.mode is Mode.FILES
        q = query.strip()
        if files_mode and not q:
            return self._list(ctx.directory or os.path.expanduser("~"))
        fq = parse_file_query(q, self._today())
        # The launcher's "All Types" menu narrows the search to a kind of file.
        if ctx.exts:
            fq.exts = list(dict.fromkeys(list(fq.exts) + [e.lstrip(".").casefold() for e in ctx.exts]))
        if ctx.only_folders:
            fq.folders_only, fq.files_only = True, False
        elif ctx.only_files:
            fq.files_only, fq.folders_only = True, False
        if not files_mode and not (fq.terms or fq.exts or fq.structured):
            return []                       # nothing a file could be called
        # In Apps mode a plain word (e.g. "voicestudio") is almost always an app name, not a
        # file name.  Only run the file backends when a name index answers or the query reads
        # like a file request, so the OS index isn't hit on every keystroke.
        if not files_mode and not (fq.exts or fq.structured or fq.explicit or fq.open_folder or fq.folder_hint) \
                and not self._fast_backend_available():
            return []
        if fq.open_folder and fq.folder_hint in self.known:             # "open downloads"
            path = self.known[fq.folder_hint]
            return [Result(title=os.path.basename(path.rstrip("\\/")) or path, kind=Kind.FOLDER, action=ActionType.BROWSE,
                           target=path, subtitle=f"Folder · {path}", score=600.0, details={"Path": path})]
        root = self.known.get(fq.folder_hint or "") if fq.folder_hint else None
        if files_mode:
            root = root or ctx.directory or os.path.expanduser("~")
        elif root is None:
            root = ""                      # the whole machine, the way Everything searches
        # The folder the search really covers: an empty root means "everything", which the
        # junk filter needs a real path for.
        scope = root or os.path.expanduser("~")
        hits, from_own = self._find(fq, root, 150 if files_mode else 40)
        hits = _filter_hits(hits, fq)
        hits = [h for h in hits if not _is_junk(h.path, scope) and not _base(h.path).startswith("~$")]
        # A plain query keeps the standard headings (Best Match, Apps, Files, ...);
        # a request with filters says what was searched.
        section = f"{SECTION_PREFIX} · {fq.label}" if (not files_mode and fq.label and fq.structured) else ""
        ranked = self._rank(fq, hits, section, apps_mode=not files_mode, preserve=from_own)
        ranked = ranked[:APPS_FILE_LIMIT if not files_mode else 200]
        if not ranked and not files_mode and fq.explicit:           # "open/find ..." found nothing: say so
            return [Result(title="No matching files found", subtitle=fq.label or "Try different words", kind=Kind.INFO,
                           action=ActionType.NOTHING, target="no-match:" + q, score=19.0)]
        return ranked

    def _find(self, fq: FileQuery, root: str, limit: int) -> tuple[list[Hit], bool]:
        """The hits and whether the own index produced them (its order is already the ranking)."""
        cache_key = f"{root}|{fq!r}"
        now = time.monotonic()
        cached = self._hits_cache.get(cache_key)
        if cached is not None and now < cached[0]:
            return cached[1]
        own = True
        try:
            hits = self._own_hits(fq, root, limit)
        except Exception:
            log.debug("own index failed", exc_info=True)
            hits = []
        if not hits:
            own = False
            for backend in (self._everything_hits, self._raycast_hits, self._windows_hits):
                try:
                    hits = backend(fq, root, limit)
                except Exception:
                    log.debug("file backend failed", exc_info=True)
                    hits = []
                if hits:
                    # Their breadth becomes ours: the next identical query is answered from here.
                    self._index().absorb(hits)
                    break
        return self._remember(cache_key, hits, own)

    def _remember(self, key: str, hits: list[Hit], own: bool = False) -> tuple[list[Hit], bool]:
        if len(self._hits_cache) > 64:                 # tiny, bounded cache: one entry per query
            self._hits_cache.clear()
        self._hits_cache[key] = (time.monotonic() + self._cache_ttl, (hits, own))
        return hits, own

    def on_reindex(self) -> None:
        self._hits_cache.clear()
        if self._own is not None:
            self._own.forget_scans()                   # the next search re-walks its roots

    def _rank(self, fq: FileQuery, hits: list[Hit], section: str, apps_mode: bool = False,
              preserve: bool = False) -> list[Result]:
        scored = []
        for h in hits:
            name = _base(h.path)
            rel = max((fuzzy_score(t, name) or 0) for t in fq.terms) if fq.terms else 0
            scored.append((rel, h.mtime, h))
        if not preserve:                 # the own index already ranks by relevance, use and recency
            by_time = fq.recent_first or fq.has_date or not fq.terms
            scored.sort(key=lambda t: (-t[1], -t[0]) if by_time else (-t[0], -t[1]))
        n = max(len(scored), 1)
        out = []
        for i, (_rel, _mt, h) in enumerate(scored):
            # In the main search the apps come first: files and folders stay below them.
            score = (10.0 + 9.0 * (1 - i / n)) if (apps_mode or section) else float(n - i)
            out.append(self._result(h, score, section))
        return out

    def _result(self, h: Hit, score: float, section: str = "") -> Result:
        name = _base(h.path) or h.path
        if name.lower().endswith(".lnk"):
            name = name[:-4]
        # A folder says what it is, a file says where it is (the reference's look).
        subtitle = _folder_label(h.path) if h.is_dir else _parent(h.path)
        details = {"Path": h.path, "Modified": _fmt_time(h.mtime) if h.mtime else "unknown",
                   "Type": _type_label(name, h.is_dir)}
        return Result(
            title=name, kind=Kind.FOLDER if h.is_dir else Kind.FILE,
            action=ActionType.BROWSE if h.is_dir else ActionType.OPEN_PATH, target=h.path,
            subtitle=subtitle,
            score=score, section=section,
            details=details)

    def _list(self, root: str) -> list[Result]:
        rows = []
        try:
            with os.scandir(root) as it:
                for e in it:
                    try:
                        st = e.stat(follow_symlinks=False)
                        rows.append(Hit(e.path, e.is_dir(follow_symlinks=False), st.st_size, st.st_mtime))
                    except OSError:
                        continue
        except OSError:
            return []
        rows.sort(key=lambda h: (not h.is_dir, os.path.basename(h.path).casefold()))
        n = len(rows)
        return [self._result(h, float(n - i)) for i, h in enumerate(rows)]
