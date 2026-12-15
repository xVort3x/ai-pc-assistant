"""Raycast's local file index, read from the plaintext ``recent-files.json`` it keeps.

Raycast writes a small JSON list of recently used files under
``%LOCALAPPDATA%\\Raycast\\index`` alongside its binary stores.  That list is the part of
Raycast's index that can be read without reverse-engineering the binary format, so it is what
this backend serves: a name/path search over the files Raycast has seen, newest first.
"""
from __future__ import annotations

import json
import logging
import os
from dataclasses import dataclass
from pathlib import Path

log = logging.getLogger(__name__)
MAX_ENTRIES = 100_000


class RaycastError(RuntimeError):
    pass


@dataclass(frozen=True)
class Hit:
    path: str
    is_dir: bool = False
    size: int = 0
    mtime: float = 0.0        # epoch seconds from modifiedAt/lastusedAt, 0.0 when absent


def default_index_path() -> Path | None:
    """Where Raycast keeps recent-files.json, or None when Raycast has never run here."""
    base = os.environ.get("LOCALAPPDATA")
    return Path(base) / "Raycast" / "index" / "recent-files.json" if base else None


def available() -> bool:
    path = default_index_path()
    return bool(path and path.is_file())


def _as_float(value) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def parse_payload(raw: str) -> list[Hit]:
    """Turn the JSON into hits (pure, so parsing is tested without a real Raycast install)."""
    try:
        data = json.loads(raw or "{}")
    except ValueError:
        log.debug("Raycast recent-files.json is not JSON")
        return []
    entries = data.get("entries") if isinstance(data, dict) else None
    hits: list[Hit] = []
    for entry in entries if isinstance(entries, list) else []:
        if not isinstance(entry, dict):
            continue
        path = str(entry.get("path") or "")
        if not path:
            continue
        mtime = _as_float(entry.get("modifiedAt")) or _as_float(entry.get("lastusedAt"))
        hits.append(Hit(path, bool(entry.get("isDirectory")), 0, mtime))
    return hits[:MAX_ENTRIES]


def search(text: str, limit: int = 8, path: Path | None = None) -> list[Hit]:
    """Raycast's recent files whose path holds every word, newest first.  Any failure is empty."""
    source = path or default_index_path()
    if source is None:
        return []
    try:
        raw = Path(source).read_text(encoding="utf-8")
    except OSError:
        return []
    terms = [t for t in (text or "").lower().split() if t]
    hits = [h for h in parse_payload(raw) if all(t in h.path.lower() for t in terms)]
    hits.sort(key=lambda h: h.mtime, reverse=True)
    return hits[:max(0, int(limit))]
