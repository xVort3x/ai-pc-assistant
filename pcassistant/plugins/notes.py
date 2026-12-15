"""Notes rows: find a note from the launcher, or open the Notes window."""
from __future__ import annotations

from ..core.models import ActionType, Kind, Result, SearchContext
from ..core.notes import NoteStore
from ..core.plugin_api import Plugin

_OPEN_WORDS = ("note", "notes", "scratch", "scratchpad", "memo", "memos")


class NotesPlugin(Plugin):
    name = "notes"

    def __init__(self, store: NoteStore):
        self.store = store

    def search(self, query: str, ctx: SearchContext) -> list[Result]:
        q = query.strip()
        if not q:
            return []
        low = q.casefold()
        out: list[Result] = []
        if low in _OPEN_WORDS:
            out.append(Result(title="Open Notes", subtitle="Your scratchpad — it saves as you type",
                              kind=Kind.FILE, action=ActionType.OPEN_NOTES, target="",
                              badge="Notes", score=120.0, details={"glyph": "snippet"}))
            return out
        if low.startswith("new note") or low.startswith("new memo"):
            out.append(Result(title="New note", subtitle="Opens a blank note and saves it as you type",
                              kind=Kind.FILE, action=ActionType.OPEN_NOTES, target="",
                              badge="Notes", score=120.0, details={"glyph": "snippet", "new": True}))
            return out
        for note in self.store.search(q)[:6]:
            out.append(Result(title=note.display_title,
                              subtitle=note.preview or "Empty note",
                              kind=Kind.FILE, action=ActionType.OPEN_NOTES, target=note.id,
                              badge="Notes", score=80.0,
                              details={"glyph": "snippet", "note_id": note.id}))
        return out
