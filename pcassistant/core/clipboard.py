"""Local clipboard history, kept in a small JSON file next to the other settings.

Only text is recorded. Entries are de-duplicated (moving a repeat to the top) and capped so the
file never grows without bound. Nothing leaves the machine.

Each entry can be pinned (stays on top) and favourited (a star in the panel). A sensitive
pattern or an explicit exclusion (from Settings) hides an entry instead of recording it.
"""
from __future__ import annotations

import json
import logging
import os
import threading
import time
from dataclasses import asdict, dataclass, replace
from pathlib import Path

log = logging.getLogger(__name__)

MAX_ITEMS = 150                              # how many clipboard entries we remember (was 120)
MAX_CHARS = 100_000          # ignore absurdly large copies (huge logs, base64 blobs)


@dataclass
class ClipItem:
    text: str
    at: float = 0.0
    image: str = ""            # a PNG on disk, when the clipboard held a picture
    pinned: bool = False       # pinned entries stay on top
    favorite: bool = False
    kind: str = "text"        # "text" or "image"
    source_app: str = ""      # which app put the copy there ("" when unknown)

    def to_dict(self) -> dict:
        return {"text": self.text, "at": self.at, "image": self.image,
                "pinned": self.pinned, "favorite": self.favorite,
                "kind": self.kind, "source_app": self.source_app}


def _clean(text: str) -> str:
    return text.replace("\r\n", "\n").replace("\r", "\n")


def _matches_any(hay: str, needles: list[str]) -> bool:
    h = hay.casefold()
    return any(n.strip() and n.strip().casefold() in h for n in needles if n.strip())


class ClipboardHistory:
    """Newest-first clipboard history. Safe to call from the UI thread and background threads."""

    def __init__(self, path: Path | None = None, limit: int = MAX_ITEMS,
                 sensitive: list[str] | None = None, exclude: list[str] | None = None):
        self.path, self.limit = path, max(1, limit)
        self.sensitive = list(sensitive or [])      # substrings; an entry containing one is hidden
        self.exclude = list(exclude or [])          # substrings too, but the entry is not recorded
        self._lock = threading.RLock()
        self._items: list[ClipItem] = []
        self._load()

    # ---------------------------------------------------------------- persistence
    def _load(self) -> None:
        if not self.path or not self.path.exists():
            return
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            items = []
            for e in raw if isinstance(raw, list) else []:
                text = _clean(str(e.get("text", "")))[:MAX_CHARS]
                image = str(e.get("image") or "")
                # Old files have no pinned/favorite/kind/source_app: the defaults apply.
                items.append(ClipItem(
                    text, float(e.get("at", 0.0)), image,
                    bool(e.get("pinned", False)), bool(e.get("favorite", False)),
                    str(e.get("kind") or ("image" if image else "text")),
                    str(e.get("source_app") or "")))
            with self._lock:
                self._items = items[:self.limit]
        except Exception:
            log.exception("clipboard history unreadable; starting empty")

    def _save(self) -> None:
        if not self.path:
            return
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            with self._lock:
                data = [asdict(e) for e in self._items]
            tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
            os.replace(tmp, self.path)
        except OSError:
            log.exception("couldn't save clipboard history")

    # ---------------------------------------------------------------- filters
    def _hidden(self, e: ClipItem) -> bool:
        """True when the entry must not be shown: excluded or matching a sensitive pattern."""
        if _matches_any(e.text, self.exclude) or _matches_any(e.text, self.sensitive):
            return True
        if _matches_any(e.image, self.sensitive) or _matches_any(e.image, self.exclude):
            return True
        return False

    def filtered(self) -> list[ClipItem]:
        """The entries that pass the exclude/sensitive filters, newest first."""
        with self._lock:
            return [e for e in self._items if not self._hidden(e)]

    # ---------------------------------------------------------------- mutation
    def add(self, text: str, kind: str = "text", source_app: str = "") -> bool:
        """Record a copy. Returns True when the history changed."""
        text = _clean(text or "")[:MAX_CHARS]
        if not text.strip():
            return False
        if _matches_any(text, self.exclude) or _matches_any(text, self.sensitive):
            return False
        with self._lock:
            if self._items and self._items[0].text == text:
                self._items[0].at = time.time()
                self._save()
                return False
            self._items = [e for e in self._items if e.text != text]
            self._items.insert(0, ClipItem(text, time.time(), "", False, False, kind, source_app))
            # A pinned entry never leaves the top.
            self._items.sort(key=lambda e: (not e.pinned, -e.at))
            del self._items[self.limit:]
        self._save()
        return True

    def add_image(self, path: str, label: str = "", source_app: str = "") -> bool:
        """Record a picture that was copied. The PNG on disk is what gets previewed."""
        if not path:
            return False
        text = _clean(label or f"image {os.path.basename(path)}")[:MAX_CHARS]
        with self._lock:
            if _matches_any(text, self.exclude) or _matches_any(text, self.sensitive):
                return False
            self._items = [e for e in self._items if e.image != path]
            self._items.insert(0, ClipItem(text, time.time(), path, False, False, "image", source_app))
            self._items.sort(key=lambda e: (not e.pinned, -e.at))
            del self._items[self.limit:]
        self._save()
        return True

    def remove(self, text: str) -> bool:
        with self._lock:
            before = len(self._items)
            self._items = [e for e in self._items if e.text != text]
            changed = len(self._items) != before
        if changed:
            self._save()
        return changed

    def clear(self) -> None:
        with self._lock:
            self._items = []
        self._save()

    # ---------------------------------------------------------------- pins
    def toggle_pinned(self, text: str) -> bool:
        with self._lock:
            for i, e in enumerate(self._items):
                if e.text == text:
                    self._items[i] = replace(e, pinned=not e.pinned)
                    self._save()
                    return True
        return False

    def toggle_favorite(self, text: str) -> bool:
        with self._lock:
            for i, e in enumerate(self._items):
                if e.text == text:
                    self._items[i] = replace(e, favorite=not e.favorite)
                    self._save()
                    return True
        return False

    # ---------------------------------------------------------------- query
    def items(self) -> list[ClipItem]:
        with self._lock:
            return list(self._items)

    def __len__(self) -> int:
        return len(self.items())

    def visible_search(self, query: str = "", limit: int = 20) -> list[ClipItem]:
        """Search over the entries that pass the exclude/sensitive filters."""
        terms = [t.casefold() for t in query.split() if t.strip()]
        out = []
        for e in self.filtered():
            hay = (e.text + " " + os.path.basename(e.image)).casefold()
            if all(t in hay for t in terms):
                out.append(e)
                if len(out) >= limit:
                    break
        return out

    def search(self, query: str = "", limit: int = 20) -> list[ClipItem]:
        terms = [t.casefold() for t in query.split() if t.strip()]
        out = []
        with self._lock:
            for e in self._items:
                hay = (e.text + " " + os.path.basename(e.image)).casefold()
                if all(t in hay for t in terms):
                    out.append(e)
                    if len(out) >= limit:
                        break
        return out
