"""Notes: a small scratchpad you can open instantly and type into.

Notes are stored in a local SQLite database (``notes.db`` next to the settings) after the
July-era ``notes.json`` file was retired.  Two promises govern how that works:

* **Your notes are never lost.**  On the first run with the new store, the legacy JSON
  file is copied to a timestamped backup *before* anything is read, the import is
  verified against the parsed count, and the legacy file is left exactly where it was.
* **Notes are encrypted at rest** (title and body, DPAPI per field, like the Gemini key)
  unless you turn it off in Settings → General.  Detection is per field, so a mixed store
  (some rows encrypted, some not) keeps working, and flipping the setting never strands a note.

The store is Qt-free; the window lives in :mod:`pcassistant.ui.notes_panel`.
"""
from __future__ import annotations

import json
import logging
import re
import os
import shutil
import sqlite3
import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path

from .settings import protect_secret, unprotect_secret

log = logging.getLogger(__name__)

MAX_BODY = 400_000
MAX_TITLE = 120
TRASH_PURGE_DAYS = 30
SCHEMA_VERSION = 1

# The starter templates offered in the Notes window ("Create from template").
TEMPLATES: dict[str, tuple[str, str]] = {
    "blank": ("Blank note", ""),
    "meeting": ("Meeting notes",
                "## Meeting notes\n\n**Date:** \n\n**Attendees:** \n\n"
                "- \n\n### Agenda\n- \n\n### Decisions\n- \n\n### Actions\n- [ ] "),
    "daily": ("Daily journal",
              "## \n\n### Morning\n- \n\n### Afternoon\n- \n\n### Evening\n- \n\n**One thing to remember:** "),
    "todo": ("Todo list",
             "## To do\n\n- [ ] \n- [ ] \n- [ ] \n\n## Done\n- [x] "),
}
TEMPLATE_ORDER = ("blank", "meeting", "daily", "todo")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS notes(
  id TEXT PRIMARY KEY,
  title TEXT NOT NULL DEFAULT '',
  body TEXT NOT NULL DEFAULT '',
  created REAL NOT NULL DEFAULT 0,
  updated REAL NOT NULL DEFAULT 0,
  pinned INTEGER NOT NULL DEFAULT 0 CHECK (pinned IN (0, 1)),
  archived INTEGER NOT NULL DEFAULT 0 CHECK (archived IN (0, 1)),
  trashed INTEGER NOT NULL DEFAULT 0 CHECK (trashed IN (0, 1)),
  trashed_at REAL NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_notes_updated ON notes(updated);
CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT);
"""


@dataclass
class Note:
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])
    title: str = ""
    body: str = ""
    created: float = 0.0
    updated: float = 0.0
    pinned: bool = False
    archived: bool = False
    trashed: bool = False
    trashed_at: float = 0.0

    def to_dict(self) -> dict:
        return {"id": self.id, "title": self.title, "body": self.body, "created": self.created,
                "updated": self.updated, "pinned": self.pinned, "archived": self.archived,
                "trashed": self.trashed, "trashed_at": self.trashed_at}

    @staticmethod
    def from_dict(raw: dict) -> "Note | None":
        if not isinstance(raw, dict):
            return None
        nid = str(raw.get("id") or "").strip()
        if not nid:
            return None
        return Note(id=nid[:32],
                    title=str(raw.get("title") or "")[:MAX_TITLE],
                    body=str(raw.get("body") or "")[:MAX_BODY],
                    created=float(raw.get("created") or 0.0),
                    updated=float(raw.get("updated") or 0.0),
                    pinned=bool(raw.get("pinned")),
                    archived=bool(raw.get("archived")),
                    trashed=bool(raw.get("trashed")),
                    trashed_at=float(raw.get("trashed_at") or 0.0))

    @property
    def display_title(self) -> str:
        """The first line of the note, or "Untitled"."""
        for line in self.body.splitlines():
            line = line.strip().lstrip("#").strip()
            if line:
                return line[:MAX_TITLE]
        return self.title.strip()[:MAX_TITLE] or "Untitled"

    @property
    def preview(self) -> str:
        body = " ".join(line.strip() for line in self.body.splitlines() if line.strip())
        body = body.lstrip("#").strip()
        return body[:140]

    @property
    def words(self) -> int:
        return len(self.body.split())


class NoteStore:
    """The notes. A SQLite file (or nothing, when ``path`` is None); encrypted per field."""

    def __init__(self, path: Path | None = None, *, encrypt: bool = True, legacy_path: Path | None = None):
        self._lock = threading.RLock()
        self._encrypt = bool(encrypt)
        self._notes: list[Note] = []
        self.migrated = 0                          # how many notes came over from notes.json
        if path is None:                            # tests / headless instances
            self._path = None
            self._legacy = None
            return
        path = Path(path)
        if path.suffix.lower() == ".json":
            self._legacy, self._path = path, path.with_suffix(".db")
        else:
            self._legacy, self._path = (Path(legacy_path) if legacy_path else path.with_suffix(".json")), path
        self._open()

    # ------------------------------------------------------------------ open / migrate
    def _connect(self) -> sqlite3.Connection | None:
        if not self._path:
            return None
        self._path.parent.mkdir(parents=True, exist_ok=True)
        con = sqlite3.connect(str(self._path), timeout=15)
        con.execute("PRAGMA journal_mode=WAL")
        return con

    def _open(self) -> None:
        try:
            con = self._connect()
        except sqlite3.Error:
            log.exception("couldn't open the notes database; keeping an empty store")
            return
        if con is None:
            return
        try:
            with con:
                con.executescript(_SCHEMA)
                con.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
            self._migrate(con)
            self._load(con)
            self.purge_trashed()                     # a bin is not an archive: 30 days and it is gone
        except Exception:
            log.exception("couldn't open the notes database; keeping an empty store")
        finally:
            con.close()

    def _migrate(self, con: sqlite3.Connection) -> None:
        """Import a legacy notes.json once. Backup first, verify after, never delete."""
        legacy = self._legacy
        if legacy is None or not legacy.exists():
            return
        with con:
            row = con.execute("SELECT value FROM meta WHERE key='migrated_from'").fetchone()
            notes_count = con.execute("SELECT COUNT(*) FROM notes").fetchone()[0]
        if row is not None or notes_count:
            return                                     # an import already happened (or the db is in use)
        try:
            raw_text = legacy.read_text(encoding="utf-8")
            raw = json.loads(raw_text)
        except Exception:
            log.exception("the legacy notes file could not be parsed; leaving it untouched")
            return
        backup = legacy.with_name(f"{legacy.name}.bak-{time.time_ns()}")
        try:
            shutil.copy2(legacy, backup)
        except OSError:
            log.exception("couldn't back up the legacy notes file; the migration stopped and nothing changed")
            return
        items = raw.get("notes") if isinstance(raw, dict) else raw
        notes = [n for n in (Note.from_dict(item) for item in (items or [])) if n is not None]
        try:
            with con:
                for note in notes:
                    con.execute(
                        "INSERT OR REPLACE INTO notes(id,title,body,created,updated,pinned,archived,trashed,trashed_at)"
                        " VALUES (?,?,?,?,?,?,?,?,?)",
                        (note.id, self._seal(note.title), self._seal(note.body), note.created, note.updated,
                         int(note.pinned), int(note.archived), int(note.trashed), note.trashed_at))
                written = con.execute("SELECT COUNT(*) FROM notes").fetchone()[0]
                if written < len(notes):
                    raise RuntimeError(f"only {written} of {len(notes)} notes were imported")
                con.execute("INSERT OR REPLACE INTO meta(key,value) VALUES('migrated_from',?)", (str(legacy),))
                con.execute("INSERT OR REPLACE INTO meta(key,value) VALUES('migrated_at',?)", (str(time.time()),))
        except Exception:
            log.exception("leaving the notes database empty; the backup is at %s", backup)
            return
        self.migrated = len(notes)
        log.info("migrated %d notes from %s (backup left at %s)", len(notes), legacy, backup)

    # ------------------------------------------------------------------ fields
    def _seal(self, text: str) -> str:
        if not text:
            return ""
        return protect_secret(text) if self._encrypt else text

    @staticmethod
    def _open_field(text: str) -> str:
        if not text:
            return ""
        if text.startswith(("dpapi:", "plain:")):
            return unprotect_secret(text)               # '' when undecryptable, never garbage bytes
        return text

    def _load(self, con: sqlite3.Connection) -> None:
        self._notes = []
        for rid, title, body, created, updated, pinned, archived, trashed, trashed_at in con.execute(
                "SELECT id,title,body,created,updated,pinned,archived,trashed,trashed_at FROM notes"):
            self._notes.append(Note(id=rid, title=self._open_field(title), body=self._open_field(body),
                                    created=float(created), updated=float(updated),
                                    pinned=bool(pinned), archived=bool(archived), trashed=bool(trashed),
                                    trashed_at=float(trashed_at or 0.0)))

    def _persist(self, note: Note) -> None:
        if not self._path:
            return
        with self._lock:
            con = self._connect()
            if con is None:
                return
            try:
                with con:
                    con.execute(
                        "INSERT OR REPLACE INTO notes(id,title,body,created,updated,pinned,archived,trashed,trashed_at)"
                        " VALUES (?,?,?,?,?,?,?,?,?)",
                        (note.id, self._seal(note.title), self._seal(note.body), note.created, note.updated,
                         int(note.pinned), int(note.archived), int(note.trashed), note.trashed_at))
            except sqlite3.Error:
                log.exception("couldn't write the note %s", note.id)
            finally:
                con.close()

    def _persist_all(self) -> None:
        if not self._path:
            return
        con = self._connect()
        if con is None:
            return
        try:
            with con:
                for note in self._notes:
                    con.execute(
                        "INSERT OR REPLACE INTO notes(id,title,body,created,updated,pinned,archived,trashed,trashed_at)"
                        " VALUES (?,?,?,?,?,?,?,?,?)",
                        (note.id, self._seal(note.title), self._seal(note.body), note.created, note.updated,
                         int(note.pinned), int(note.archived), int(note.trashed), note.trashed_at))
        finally:
            con.close()

    # ------------------------------------------------------------------ reading
    def notes(self) -> list[Note]:
        with self._lock:
            return list(self._notes)

    def get(self, note_id: str) -> Note | None:
        with self._lock:
            return next((n for n in self._notes if n.id == note_id), None)

    def search(self, query: str = "") -> list[Note]:
        """Pinned notes first, then the most recently changed; a query filters on the text."""
        q = query.strip().casefold()
        with self._lock:
            items = list(self._notes)
        if q:
            items = [n for n in items if q in n.title.casefold() or q in n.body.casefold()]
        items.sort(key=lambda n: (not n.pinned, -n.updated))
        return items

    # ------------------------------------------------------------------ views
    VIEWS = ("all", "favorites", "list", "archived", "trashed", "checklists")

    def view(self, name: str = "all", query: str = "") -> list[Note]:
        items = self.search(query)
        if name == "favorites":
            items = [n for n in items if n.pinned and not n.trashed]
        elif name == "archived":
            items = [n for n in items if n.archived and not n.trashed]
        elif name == "trashed":
            items = [n for n in items if n.trashed]
        elif name == "checklists":
            items = [n for n in items if not n.trashed and re.search(r"(?m)^\s*[-*+]\s+\[( |x|X)\]", n.body)]
        elif name == "list":
            items = [n for n in items if not n.trashed]
            items.sort(key=lambda n: -n.updated)
        else:
            items = [n for n in items if not n.trashed and not n.archived]
        return items

    def count(self, name: str = "all") -> int:
        return len(self.view(name))

    # ------------------------------------------------------------------ writing
    def create(self, title: str = "", body: str = "") -> Note:
        now = time.time()
        note = Note(title=title[:MAX_TITLE], body=body[:MAX_BODY], created=now, updated=now)
        with self._lock:
            self._notes.append(note)
        self._persist(note)
        return note

    def get_or_create(self, title: str) -> Note:
        """Open the note with exactly this title, or make it (the daily journal)."""
        title = title[:MAX_TITLE]
        with self._lock:
            existing = next((n for n in self._notes if n.title.casefold() == title.casefold()), None)
        return existing or self.create(title=title)

    def update(self, note: Note) -> Note:
        with self._lock:
            note.updated = time.time()
            for i, existing in enumerate(self._notes):
                if existing.id == note.id:
                    self._notes[i] = note
                    break
            else:
                self._notes.append(note)
        self._persist(note)
        return note

    def save_body(self, note_id: str, body: str, title: str = "") -> Note | None:
        note = self.get(note_id)
        if note is None:
            return None
        note.body = body[:MAX_BODY]
        if title:
            note.title = title[:MAX_TITLE]
        return self.update(note)

    def toggle_pin(self, note_id: str) -> Note | None:
        note = self.get(note_id)
        if note is None:
            return None
        note.pinned = not note.pinned
        return self.update(note)

    def duplicate(self, note_id: str) -> Note | None:
        note = self.get(note_id)
        if note is None:
            return None
        return self.create(title=note.title, body=note.body)

    def set_flag(self, note_id: str, *, archived: bool | None = None, trashed: bool | None = None) -> Note | None:
        note = self.get(note_id)
        if note is None:
            return None
        if archived is not None:
            note.archived = archived
            if archived:
                note.pinned = False
        if trashed is not None:
            note.trashed = trashed
            if trashed:
                note.archived = False
                note.pinned = False
                note.trashed_at = time.time()
            else:
                note.trashed_at = 0.0
        return self.update(note)

    def delete(self, note_id: str) -> bool:
        with self._lock:
            before = len(self._notes)
            self._notes = [n for n in self._notes if n.id != note_id]
            removed = len(self._notes) != before
        if removed:
            if self._path:
                try:
                    con = self._connect()
                    if con is not None:
                        with con:
                            con.execute("DELETE FROM notes WHERE id=?", (note_id,))
                        con.close()
                except sqlite3.Error:
                    log.exception("couldn't delete note %s", note_id)
        return removed

    def purge_trashed(self) -> int:
        """Delete the trashed notes that have been sitting there for 30 days. Returns how many."""
        cutoff = time.time() - TRASH_PURGE_DAYS * 86400
        with self._lock:
            stale = [n for n in self._notes if n.trashed and n.trashed_at and n.trashed_at < cutoff]
            if not stale:
                return 0
            stale_ids = {n.id for n in stale}
            self._notes = [n for n in self._notes if n.id not in stale_ids]
        if self._path:
            try:
                con = self._connect()
                if con is not None:
                    with con:
                        con.executemany("DELETE FROM notes WHERE id=?", [(i,) for i in stale_ids])
                    con.close()
            except sqlite3.Error:
                log.exception("couldn't purge the trash")
        log.info("purged %d trashed notes older than %d days", len(stale_ids), TRASH_PURGE_DAYS)
        return len(stale_ids)

    # ------------------------------------------------------------------ disk
    def save(self) -> None:
        """Rewrite every note (kept for the older call sites and tests)."""
        self._persist_all()
