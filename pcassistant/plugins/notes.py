"""Notes rows: search note bodies from the launcher.

Opening the Notes window is owned by the single `notes` feature row in
`FeaturesPlugin`, so this plugin only ever returns content matches.
"""
from __future__ import annotations

from ..core.models import ActionType, Kind, Result, SearchContext
from ..core.notes import NoteStore
from ..core.plugin_api import Plugin


class NotesPlugin(Plugin):
    name = "notes"

    def __init__(self, store: NoteStore):
        self.store = store

    def search(self, query: str, ctx: SearchContext) -> list[Result]:
        q = query.strip()
        if not q:
            return []
        out: list[Result] = []
        for note in self.store.search(q)[:6]:
            out.append(Result(title=note.display_title,
                              subtitle=note.preview or "Empty note",
                              kind=Kind.FILE, action=ActionType.OPEN_NOTES, target=note.id,
                              badge="Notes", score=80.0,
                              details={"glyph": "snippet", "note_id": note.id}))
        return out
