"""Content search through DigUp: type `dig: <words>` (or `content:`) in the launcher.

DigUp indexes what is *inside* the chosen files (text, pictures, PDFs, audio,
video) with a local embedding model, so `dig: the clause about pets in the
lease` finds the PDF page, not just files named "lease". The plugin stays
silent until the prefix appears — a semantic query on every keystroke would
hijack ordinary app/file search — and it never spawns anything at startup:
the helper process starts on the first `dig:` query and stays warm after.

`dig: code: <words>` searches DigUp's code index when code search is on there.
Indexing, folder choice and the model are DigUp's own affair; the launcher
only ever reads results and opens the file.
"""
from __future__ import annotations

import logging
import os
import re
import time
from pathlib import Path
from typing import Callable

from ..core import digup as digup_core
from ..core.digup import DigUpClient, DigUpError, DigUpNotFound, DigUpTimeout
from ..core.models import ActionType, Kind, Mode, Result, SearchContext
from ..core.plugin_api import Plugin
from ..core.settings import Settings

log = logging.getLogger(__name__)
PREFIXES = ("dig:", "content:")
SEARCH_TIMEOUT = 0.85          # inside the router's 1 s deadline; warm answers take ~ms
NOT_FOUND_HINT = ("DigUp isn't installed. Get it at digup.arahim.dev, pick your folders "
                  "there once, then search inside files here with dig:")
_WARMING = ("DigUp is starting — its first search loads the model (a few seconds, once). "
            "Keep typing or search again.")
_BACKOFF = 30.0                # after a helper failure, don't respawn on every keystroke
_KIND_LABELS = {"pdf": "PDF", "doc": "Doc", "image": "Image", "screenshot": "Screenshot",
                "audio": "Audio", "video": "Video", "code": "Code"}


def _clock(seconds: float) -> str:
    total = int(seconds)
    return f"{total // 3600}:{total // 60 % 60:02d}:{total % 60:02d}" if total >= 3600 \
        else f"{total // 60}:{total % 60:02d}"


def _location(hit) -> str:
    """Where in the file the hit sits, mirroring DigUp's own `location()`."""
    if hit.loc is None:
        return ""
    if hit.segment in ("page", "pageImage"):
        return f"page {int(hit.loc)}"
    if hit.segment == "audio":
        return f"at {_clock(hit.loc)} (sound)"
    if hit.segment == "frame":
        return f"at {_clock(hit.loc)}"
    if hit.segment == "chunk":
        return f"part {int(hit.loc)}"
    if hit.segment == "lines":
        return f"lines {int(hit.loc)}–{int(hit.loc_end or hit.loc)}"
    if hit.segment == "cells":
        return f"cell {int(hit.loc)}" if hit.loc == hit.loc_end else f"cells {int(hit.loc)}–{int(hit.loc_end or hit.loc)}"
    if hit.segment == "ocr":
        return "text in image"
    return ""


def _one_line(text: str, limit: int = 160) -> str:
    flat = re.sub(r"\s+", " ", text or "").strip()
    return flat if len(flat) <= limit else flat[:limit - 1].rstrip() + "…"


class DigUpPlugin(Plugin):
    name = "digup_search"
    modes = frozenset({Mode.APPS, Mode.FILES})

    def __init__(self, get_settings: Callable[[], Settings] = Settings,
                 client_factory: Callable[..., DigUpClient] | None = None):
        self.get_settings = get_settings
        self._factory = client_factory or self._default_client
        self._client: DigUpClient | None = None
        self._client_key: tuple | None = None
        self._find_cache: tuple[float, str | None] = (0.0, None)
        self._dead_until = 0.0
        self._dead_reason = ""

    # --------------------------------------------------------------- client
    def _exe(self, configured: str) -> str | None:
        now = time.monotonic()
        if now < self._find_cache[0]:
            return self._find_cache[1]
        found = digup_core.find_digup(configured)
        self._find_cache = (now + 10.0, found)
        return found

    def _default_client(self, exe: str, s: Settings) -> DigUpClient:
        own = digup_core.own_settings()
        roots = list(s.digup_folders) or own.get("folders") or [os.path.expanduser("~")]
        return DigUpClient(
            exe, roots,
            skipped=own.get("skipped", []), skip_types=own.get("skip_types", []),
            code_roots=own.get("code_folders", []), code_skipped=own.get("code_skipped", []),
            index_dir=s.digup_index or str(digup_core.default_index_dir()))

    def _get_client(self, s: Settings) -> DigUpClient:
        try:
            own_mtime = digup_core.own_settings_path().stat().st_mtime
        except OSError:
            own_mtime = 0.0
        key = (s.digup_path, tuple(s.digup_folders), s.digup_index, own_mtime)
        if self._client is None or key != self._client_key:
            exe = self._exe(s.digup_path)
            if not exe:
                self._find_cache = (0.0, None)
                raise DigUpNotFound(NOT_FOUND_HINT)
            if self._client is not None:
                self._client.close()
            self._client = self._factory(exe, s)
            self._client_key = key
        return self._client

    def status(self) -> tuple[bool, str]:
        """Cheap, spawn-free health line for the Settings dialog."""
        s = self.get_settings()
        if not s.digup_enabled:
            return False, "DigUp search is off."
        exe = self._exe(s.digup_path)
        if not exe:
            return False, NOT_FOUND_HINT
        index = Path(s.digup_index) if s.digup_index else digup_core.default_index_dir()
        if not (index / "index.sqlite").is_file():
            return False, (f"DigUp found at {exe}, but nothing is indexed yet — open DigUp once "
                           "and pick the folders to search.")
        return True, f"DigUp found at {exe}; content search answers inside the launcher with dig:"

    # --------------------------------------------------------------- search
    @staticmethod
    def _trigger(query: str) -> str | None:
        """The query after `dig:`/`content:`, or None when it isn't ours."""
        text = query.strip()
        low = text.lower()
        for prefix in PREFIXES:
            if low.startswith(prefix):
                return text[len(prefix):].strip()
        return None

    @staticmethod
    def _info(text: str, query: str, score: float = 95.0) -> Result:
        return Result(title="DigUp", subtitle=text, kind=Kind.INFO,
                      action=ActionType.NOTHING, target="digup:" + query, score=score)

    def search(self, query: str, ctx: SearchContext) -> list[Result]:
        q = self._trigger(query)
        if q is None:
            return []
        s = self.get_settings()
        if not s.digup_enabled:
            return [self._info("DigUp search is off — turn it on in Settings → File search.", q)]
        if not q:
            return [self._info("Describe what's inside the file: dig: the clause about pets in the lease", q)]
        code = q.lower().startswith("code:")
        if code:
            q = q[len("code:"):].strip()
            if not q:
                return [self._info("Describe what the code does: dig: code: retry a failed call", q)]
        if time.monotonic() < self._dead_until:
            return [self._info(self._dead_reason, q)]
        try:
            hits, meaning = self._get_client(s).search(q, limit=20, code=code,
                                                       timeout=SEARCH_TIMEOUT)
        except DigUpTimeout:
            return [self._info(_WARMING, q)]                 # helper keeps loading in the background
        except DigUpNotFound as e:
            self._client, self._client_key = None, None
            return [self._info(str(e), q)]
        except DigUpError as e:
            log.warning("DigUp search failed (%s)", e)
            if self._client is not None:
                self._client.close()
            self._client, self._client_key = None, None
            self._dead_until, self._dead_reason = time.monotonic() + _BACKOFF, f"DigUp: {e}"
            return [self._info(self._dead_reason, q)]
        if not hits:
            scope = "code index" if code else "your files"
            return [self._info(f"No DigUp matches in {scope} for “{q}”. Is it in a folder DigUp indexes?", q)]
        return self._rows(hits, meaning, code)

    def _rows(self, hits, meaning: bool, code: bool) -> list[Result]:
        out: list[Result] = []
        seen: set[str] = set()
        for hit in hits:
            path = hit.path
            if not path or path.casefold() in seen:
                continue                     # one row per file: DigUp's best segment wins
            seen.add(path.casefold())
            name = os.path.basename(path.rstrip("\\/")) or path
            excerpt = _one_line(hit.excerpt)
            where = _location(hit)
            badge = f"DigUp · {_KIND_LABELS.get(hit.kind, hit.kind.capitalize())}" if hit.kind else "DigUp"
            if not meaning:
                badge += " · words only"
            details = {"Path": path, "Type": _KIND_LABELS.get(hit.kind, hit.kind.capitalize()) if hit.kind else "file"}
            if excerpt:
                details["Match"] = excerpt
            if where:
                details["Location"] = where
            if hit.score:
                details["Relevance"] = f"{hit.score:.1f}"
            subtitle = excerpt or where or _parent(path)
            out.append(Result(
                title=name, kind=Kind.FILE, action=ActionType.OPEN_PATH, target=path,
                subtitle=subtitle, badge=badge, score=100.0 - len(out),
                details=details))
        return out

    def on_reindex(self) -> None:
        if self._client is not None:
            self._client.reload()
        self._find_cache = (0.0, None)
        self._dead_until = 0.0


def _parent(path: str) -> str:
    return re.sub(r"[\\/][^\\/]*$", "", path.rstrip("\\/")) or path
