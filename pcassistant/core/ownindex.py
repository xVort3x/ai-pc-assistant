"""The launcher's own file index: one SQLite FTS5 store that fuses the other three backends.

Each of the three backends lends it one strength:

* **Everything** — speed and precision.  A term must appear, exactly, in the path; terms are
  ANDed and prefix-matched, so "port itin" finds ``Portugal_Itinerary.docx`` the way Everything
  would, not the way a substring LIKE would.
* **Windows Search** — accuracy.  FTS5's bm25 ranks by relevance and weights the file name far
  above the folder, so a name hit outranks a path that merely contains the word.
* **Raycast** — extensiveness.  Opening a result bumps its usage, and everything a live backend
  returns is folded back in, so the store grows towards what this operator actually touches.

One file, one connection, answers in single-digit milliseconds.  The store is scoped: it only
walks a folder when a concrete folder scopes the search, keeps that walk for ``TTL`` seconds, and
records a generation per scan so entries deleted from disk are dropped on the next walk.
"""
from __future__ import annotations

import logging
import os
import re
import sqlite3
import threading
import time
from pathlib import Path

from .everything import Hit

log = logging.getLogger(__name__)

TTL = 30.0                      # seconds a folder walk stays fresh
MAX_WALK = 60_000               # files per walk; a bigger root is truncated, not hung on
MAX_DEPTH = 8
SKIP_DIRS = {"$recycle.bin", "node_modules", ".git", "__pycache__", "winsxs", "servicing",
             "system volume information", "appdata"}
WORD = re.compile(r"[^0-9A-Za-z\u00c0-\u02ff\u0370-\u1fff\u2c00-\ud7ff]+")

_SCHEMA = """
create table if not exists files(
    path text primary key, name text not null, is_dir integer not null,
    size integer not null default 0, mtime real not null default 0,
    usage integer not null default 0, last_used real not null default 0,
    path_lower text not null, scan_gen integer not null default 0);
create index if not exists files_lower on files(path_lower);
create virtual table if not exists ix using fts5(
    path, name, content='files', content_rowid='rowid', tokenize='unicode61');
create trigger if not exists files_ai after insert on files begin
    insert into ix(rowid, path, name) values (new.rowid, new.path, new.name); end;
create trigger if not exists files_ad after delete on files begin
    insert into ix(ix, rowid, path, name) values ('delete', old.rowid, old.path, old.name); end;
create trigger if not exists files_au after update on files begin
    insert into ix(ix, rowid, path, name) values ('delete', old.rowid, old.path, old.name);
    insert into ix(rowid, path, name) values (new.rowid, new.path, new.name); end;
"""


def default_db_path() -> Path:
    """``%APPDATA%\\PCAssistant\\ownindex.db``, where the rest of the app's state lives."""
    env = os.environ.get("AIPC_INDEX_DB")
    if env:
        return Path(env)
    base = os.environ.get("APPDATA") or os.path.expanduser("~")
    return Path(base) / "PCAssistant" / "ownindex.db"


def query_words(text: str) -> list[str]:
    """Split a query the way FTS5's unicode61 tokenizer does, so globs and quotes still match."""
    return [w for part in (text or "").split() for w in WORD.split(part) if w][:12]


def _recency(mtime: float, now: float) -> float:
    if not mtime:
        return 0.0
    return max(0.0, 3.0 - max(0.0, now - mtime) / 86_400.0 / 30.0)


class OwnIndex:
    """The fused store.  Pure reads are safe from any thread; the connection is serialised."""

    def __init__(self, db_path: str | Path | None = None, exclude: list[str] | None = None):
        self.db_path = Path(db_path) if db_path else default_db_path()
        self._conn: sqlite3.Connection | None = None
        self._lock = threading.RLock()
        self._scanned: dict[str, float] = {}
        # Path fragments the operator never wants indexed (a sync folder, a build output).
        self.exclude = [e for e in (exclude or []) if str(e).strip()]

    # ---------------------------------------------------------------- store
    def _db(self) -> sqlite3.Connection:
        with self._lock:
            if self._conn is None:
                self.db_path.parent.mkdir(parents=True, exist_ok=True)
                c = sqlite3.connect(str(self.db_path), timeout=2.0, check_same_thread=False)
                c.execute("pragma journal_mode=wal")
                c.executescript(_SCHEMA)
                c.commit()
                self._conn = c
            return self._conn

    def count(self) -> int:
        try:
            with self._lock:
                return int(self._db().execute("select count(*) from files").fetchone()[0])
        except sqlite3.Error:
            log.debug("own index count failed", exc_info=True)
            return 0

    def clear(self) -> None:
        with self._lock:
            self._db().execute("delete from files")
            self._db().commit()
        self._scanned.clear()

    # ---------------------------------------------------------------- meta
    def db_size(self) -> int:
        """Size of the SQLite file in bytes."""
        try:
            return self.db_path.stat().st_size
        except OSError:
            return 0

    def walked_roots(self) -> list[str]:
        """Distinct root folders that have been walked (inferred from path_lower prefixes)."""
        try:
            with self._lock:
                rows = self._db().execute(
                    "select distinct path_lower from files where scan_gen > 0"
                ).fetchall()
            # Group by first path component after the drive letter
            roots = {}
            for (path_lower,) in rows:
                if not path_lower:
                    continue
                parts = path_lower.split(os.sep)
                if len(parts) < 2:
                    continue
                # Build the root path: drive + first folder
                root = os.sep.join(parts[:2]) + os.sep
                roots.setdefault(root, 0)
                roots[root] += 1
            # Sort by file count descending, take top 8
            sorted_roots = sorted(roots.items(), key=lambda kv: -kv[1])[:8]
            return [r for r, _ in sorted_roots]
        except (sqlite3.Error, OSError, ValueError):
            return []

    # ---------------------------------------------------------------- write
    def _upsert(self, rows: list[tuple]) -> int:
        if not rows:
            return 0
        with self._lock:
            c = self._db()
            c.executemany(
                "insert into files(path, name, is_dir, size, mtime, path_lower, scan_gen) "
                "values(?,?,?,?,?,?,?) on conflict(path) do update set "
                "size=excluded.size, mtime=excluded.mtime, is_dir=excluded.is_dir, "
                "scan_gen=excluded.scan_gen where files.mtime<>excluded.mtime "
                "or files.size<>excluded.size or files.scan_gen<>excluded.scan_gen", rows)
            c.commit()
        return len(rows)

    def ensure(self, root: str, ttl: float = TTL) -> int:
        """Walk ``root`` into the store, at most once per ``ttl`` seconds.  Empty root: no walk."""
        if not root:
            return 0
        try:
            if not os.path.isdir(root):
                return 0
        except (OSError, ValueError):
            return 0
        now = time.monotonic()
        if now - self._scanned.get(root, 0.0) < ttl:
            return 0
        self._scanned[root] = now
        try:
            return self._walk(root)
        except Exception:
            log.warning("own index walk failed for %s", root, exc_info=True)
            return 0

    def _walk(self, root: str) -> int:
        gen = int(time.time() * 1000)
        low = os.path.normcase(os.path.abspath(root)).rstrip("\\/") + os.sep
        excluded = [e.casefold() for e in self.exclude]
        rows: list[tuple] = []
        n = 0
        stack = [(root, 0)]
        while stack and n < MAX_WALK:
            folder, depth = stack.pop()
            try:
                it = os.scandir(folder)
            except OSError:
                continue
            with it:
                for entry in it:
                    try:
                        st = entry.stat(follow_symlinks=False)
                    except OSError:
                        continue
                    is_dir = entry.is_dir(follow_symlinks=False)
                    path = entry.path
                    if excluded and any(x in path.casefold() for x in excluded):
                        continue                    # never walked, never indexed
                    rows.append((path, os.path.basename(path), 1 if is_dir else 0,
                                 0 if is_dir else st.st_size, st.st_mtime,
                                 os.path.normcase(os.path.abspath(path)), gen))
                    n += 1
                    if is_dir and depth < MAX_DEPTH and entry.name.casefold() not in SKIP_DIRS:
                        stack.append((path, depth + 1))
                    if n >= MAX_WALK:
                        break
        if not rows:
            return 0
        self._upsert(rows)
        with self._lock:                                   # entries gone from disk leave the store
            c = self._db()
            c.execute("delete from files where scan_gen < ? and path_lower like ?", (gen, low + "%"))
            c.commit()
        return len(rows)

    def note_open(self, path: str) -> None:
        """Raycast's half: the files the operator actually opens rank higher next time."""
        if not path:
            return
        try:
            with self._lock:
                c = self._db()
                c.execute("update files set usage=usage+1, last_used=? where path_lower=?",
                          (time.time(), os.path.normcase(os.path.abspath(path))))
                c.commit()
        except (sqlite3.Error, OSError, ValueError):
            log.debug("own index usage bump failed", exc_info=True)

    def forget_scans(self) -> None:
        """Drop the walk timestamps so the next search re-reads the folders from disk."""
        self._scanned.clear()

    def absorb(self, hits: list[Hit]) -> None:
        """Fold a live backend's answer into the store, so its breadth becomes ours."""
        rows = [(h.path, os.path.basename(h.path), 1 if h.is_dir else 0,
                 int(h.size or 0), float(h.mtime or 0.0), os.path.normcase(os.path.abspath(h.path)), 0)
                for h in hits if getattr(h, "path", "")]
        try:
            self._upsert(rows)
        except (sqlite3.Error, OSError, ValueError):
            log.debug("own index absorb failed", exc_info=True)

    # ---------------------------------------------------------------- read
    def search(self, text: str, limit: int = 20, root: str = "", exts: list[str] | tuple[str, ...] = (),
               folders_only: bool = False) -> list[Hit]:
        """Relevance-ranked hits: every query word must appear, the file name counts triple."""
        words = query_words(text)
        conds: list[str] = []
        args: list = []
        if words:
            match = " AND ".join(f'"{w}"*' for w in words)
            conds.append("ix match ?")
            args.append(match)
        elif exts or folders_only:
            conds.append("1=1")
        else:
            return []
        if root:
            low = os.path.normcase(os.path.abspath(root)).rstrip("\\/")
            conds.append("(f.path_lower = ? or f.path_lower like ?)")
            args += [low, low + os.sep + "%"]
        if exts:
            conds.append("(" + " or ".join("f.path_lower like ?" for _ in exts) + ")")
            args += ["%." + e.lstrip(".").casefold() for e in exts]
        if folders_only:
            conds.append("f.is_dir = 1")
        sql = ("select f.path, f.is_dir, f.size, f.mtime, f.usage, f.last_used, bm25(ix, 0.5, 3.0) "
               "from ix join files f on f.rowid = ix.rowid where " + " and ".join(conds) +
               " order by 7 limit ?")
        try:
            with self._lock:
                rows = self._db().execute(sql, args + [max(limit * 8, 80)]).fetchall()
        except sqlite3.Error:
            log.debug("own index query failed", exc_info=True)
            return []
        now = time.time()
        scored = [(min(r[4] or 0, 25) * 0.6 + _recency(r[5] or r[3], now) - r[6], r) for r in rows]
        scored.sort(key=lambda t: -t[0])
        return [Hit(r[0], bool(r[1]), int(r[2] or 0), float(r[3] or 0.0)) for _s, r in scored[:max(0, limit)]]
