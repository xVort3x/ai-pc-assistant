"""Persistent pins, recents and usage counts (JSON, atomic writes)."""
from __future__ import annotations

import json
import logging
import os
import threading
import time
from datetime import datetime
from pathlib import Path

from .models import Result

log = logging.getLogger(__name__)
MAX_RECENTS = 20


class StateStore:
    def __init__(self, path: Path | None = None):
        self._path = path
        self._lock = threading.RLock()
        self._data: dict = {"pins": [], "recents": [], "uses": {}}
        if path and path.exists():
            try:
                loaded = json.loads(path.read_text(encoding="utf-8"))
                self._data.update({k: loaded[k] for k in self._data if k in loaded})
            except Exception:
                log.exception("state file unreadable; starting empty")
        self._pin_ids: set[str] = set()
        self._recent_ids: set[str] = set()
        self._reindex_ids()

    def _reindex_ids(self) -> None:
        """Cache the ids of the pinned and recent rows.

        `is_pinned`/`is_recent` are called once per search hit, so rebuilding the Result
        objects (and casefolding the target) every time was the launcher's biggest cost.
        """
        self._pin_ids = {Result.from_dict(d).id for d in self._data["pins"]}
        self._recent_ids = {Result.from_dict(d).id for d in self._data["recents"]}

    def _save(self) -> None:
        if not self._path:
            return
        tmp = self._path.with_suffix(".tmp")
        try:
            tmp.write_text(json.dumps(self._data, indent=1), encoding="utf-8")
        except OSError:
            # A file lock (antivirus, a sync client) must never break a launch.
            log.exception("couldn't write the state file")
            return
        for attempt in range(6):
            try:
                os.replace(tmp, self._path)
                return
            except PermissionError:
                if attempt == 5:
                    log.exception("couldn't write the state file")
                    return
                time.sleep(0.05 * (attempt + 1))
            except OSError:
                log.exception("couldn't write the state file")
                return

    # pins
    def pins(self) -> list[Result]:
        with self._lock:
            return [Result.from_dict(d) for d in self._data["pins"]]

    def is_pinned(self, rid: str) -> bool:
        with self._lock:
            return rid in self._pin_ids

    def toggle_pin(self, result: Result) -> bool:
        """Returns True if the result is now pinned."""
        with self._lock:
            keep = [d for d in self._data["pins"] if Result.from_dict(d).id != result.id]
            pinned = len(keep) == len(self._data["pins"])
            if pinned:
                keep.insert(0, result.to_dict())
            self._data["pins"] = keep
            self._reindex_ids()
            self._save()
            return pinned

    # recents / usage
    def recents(self, limit: int = MAX_RECENTS) -> list[Result]:
        with self._lock:
            return [Result.from_dict(d) for d in self._data["recents"][:limit]]

    def is_recent(self, rid: str) -> bool:
        with self._lock:
            return rid in self._recent_ids

    def _bump_use(self, result: Result) -> None:
        u = self._data["uses"].setdefault(result.id, {"count": 0, "last_used": ""})
        u["count"] += 1
        u["last_used"] = datetime.now().isoformat(timespec="seconds")

    def record_open(self, result: Result) -> None:
        """Record an open for frecency ranking. Never touches recents, so a plain
        file open can't launder trust into a "recent app"."""
        with self._lock:
            self._bump_use(result)
            self._save()

    def record_launch(self, result: Result) -> None:
        """Only call for launches the policy trusted (LAUNCH_NOW): this is what stops a
        confirmed executable from becoming a Level 1 'recent app' (trust laundering)."""
        with self._lock:
            rec = [d for d in self._data["recents"] if Result.from_dict(d).id != result.id]
            rec.insert(0, result.to_dict())
            self._data["recents"] = rec[:MAX_RECENTS]
            self._bump_use(result)
            self._reindex_ids()
            self._save()

    def remove_recent(self, rid: str) -> None:
        with self._lock:
            self._data["recents"] = [d for d in self._data["recents"] if Result.from_dict(d).id != rid]
            self._reindex_ids()
            self._save()

    def uses(self, rid: str) -> tuple[int, str]:
        with self._lock:
            u = self._data["uses"].get(rid)
            return (u["count"], u["last_used"]) if u else (0, "")

    def reset_learning(self) -> None:
        """Forget what was opened and how often; pins and recents survive.

        This is the "why does it keep ranking that first?" answer: the frecency boost goes
        back to zero, and the ranking is the plain relevance again.
        """
        with self._lock:
            self._data["uses"] = {}
            self._save()
