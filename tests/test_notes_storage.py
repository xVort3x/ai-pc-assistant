"""The notes store: SQLite at rest, DPAPI-sealed fields, and the legacy-JSON migration.

These tests touch the real crypto (DPAPI) because "we think it encrypts" is not a check.
"""
import json
import sqlite3
import time

from pcassistant.core.notes import NoteStore
from pcassistant.core.settings import unprotect_secret

LEGACY = {"notes": [
    {"id": "aaaabbbbcccc", "title": "Old note", "body": "hello migration", "created": 1.0, "updated": 2.0,
     "pinned": True, "archived": False, "trashed": False},
    {"id": "ddd123456789", "title": "", "body": "## Untitled body note\nline two", "created": 3.0, "updated": 4.0,
     "pinned": False, "archived": True, "trashed": False},
]}


def test_fresh_store_is_empty(tmp_path):
    store = NoteStore(tmp_path / "notes.db")
    assert store.notes() == [] and store.count("all") == 0 and store.migrated == 0


def test_create_get_and_persistence_across_open(tmp_path):
    db = tmp_path / "notes.db"
    store = NoteStore(db)
    note = store.create(body="remember this")
    store2 = NoteStore(db)
    again = store2.get(note.id)
    assert again is not None and again.body == "remember this"


def test_fields_are_sealed_at_rest(tmp_path):
    db = tmp_path / "notes.db"
    store = NoteStore(db)
    store.create(title="secret title", body="secret body")
    con = sqlite3.connect(str(db))
    raw_title, raw_body = con.execute("SELECT title, body FROM notes").fetchone()
    con.close()
    assert "secret title" not in raw_title
    assert raw_title.startswith(("dpapi:", "plain:"))
    assert "secret body" not in raw_body
    assert unprotect_secret(raw_title) == "secret title"
    assert unprotect_secret(raw_body) == "secret body"


def test_mixed_store_encrypt_off_and_on_roundtrips(tmp_path):
    db = tmp_path / "notes.db"
    store = NoteStore(db, encrypt=False)
    store.create(title="plain title", body="plain body")
    store_back = NoteStore(db, encrypt=True)          # user flips encryption on later
    for n in store_back.notes():
        assert n.title == "plain title" and n.body == "plain body"
    store_back.create(title="sealed later", body="sealed body")
    store_flip = NoteStore(db, encrypt=False)          # and off again: old rows still readable
    bodies = {n.title: n.body for n in store_flip.notes()}
    assert bodies["plain title"] == "plain body" and bodies["sealed later"] == "sealed body"


def test_migration_from_dict_format(tmp_path):
    legacy = tmp_path / "notes.json"
    legacy.write_text(json.dumps(LEGACY), encoding="utf-8")
    store = NoteStore(tmp_path / "notes.db", legacy_path=legacy)
    assert store.migrated == 2
    notes = store.notes()
    assert {n.id for n in notes} == {"aaaabbbbcccc", "ddd123456789"}
    pinned = store.get("aaaabbbbcccc")
    assert pinned.pinned and pinned.body == "hello migration"
    assert unprotect_secret(sqlite3.connect(str(tmp_path / "notes.db")).execute(
        "SELECT body FROM notes WHERE id='aaaabbbbcccc'").fetchone()[0]) == "hello migration"


def test_migration_from_bare_list_format(tmp_path):
    legacy = tmp_path / "notes.json"
    legacy.write_text(json.dumps(LEGACY["notes"]), encoding="utf-8")
    store = NoteStore(tmp_path / "notes.db", legacy_path=legacy)
    assert store.migrated == 2


def test_migration_backs_up_verifies_and_never_touches_the_original(tmp_path):
    legacy = tmp_path / "notes.json"
    original = json.dumps(LEGACY)
    legacy.write_text(original, encoding="utf-8")
    before = legacy.read_text(encoding="utf-8")
    store = NoteStore(tmp_path / "notes.db", legacy_path=legacy)
    assert store.migrated == 2
    assert legacy.read_text(encoding="utf-8") == before          # the original is byte-identical
    backups = list(tmp_path.glob("notes.json.bak-*"))
    assert len(backups) == 1
    assert json.loads(backups[0].read_text(encoding="utf-8")) == LEGACY   # the backup parses too


def test_unreadable_legacy_starts_empty_and_legacy_stays(tmp_path):
    legacy = tmp_path / "notes.json"
    legacy.write_text("{not json at all", encoding="utf-8")
    store = NoteStore(tmp_path / "notes.db", legacy_path=legacy)
    assert store.notes() == [] and store.migrated == 0
    assert legacy.read_text(encoding="utf-8") == "{not json at all"
    assert list(tmp_path.glob("notes.json.bak-*")) == []          # no backup, no half import


def test_trashed_notes_purge_after_thirty_days(tmp_path):
    db = tmp_path / "notes.db"
    store = NoteStore(db)
    note = store.create(body="old trash")
    store.set_flag(note.id, trashed=True)
    con = sqlite3.connect(str(db))                                  # backdate the trash entry
    con.execute("UPDATE notes SET trashed_at=? WHERE id=?", (time.time() - 31 * 86400, note.id))
    con.commit(); con.close()
    store = NoteStore(db)                                           # reopening purges
    assert store.get(note.id) is None
    recent = store.create(body="fresh trash")
    store.set_flag(recent.id, trashed=True)
    assert store.purge_trashed() == 0                               # yesterday's trash stays


def test_get_or_create_finds_todays_journal_twice(tmp_path):
    store = NoteStore(tmp_path / "notes.db")
    first = store.get_or_create("2026-11-18")
    second = store.get_or_create("2026-11-18")
    assert first.id == second.id
    other = store.get_or_create("2026-11-19")
    assert other.id != first.id


def test_save_body_round_trips_and_counts_words(tmp_path):
    store = NoteStore(tmp_path / "notes.db")
    note = store.create(body="")
    store.save_body(note.id, "one two three four")
    again = store.get(note.id)
    assert again.body == "one two three four" and again.words == 4


def test_checklists_view_finds_only_checkbox_notes(tmp_path):
    store = NoteStore(tmp_path / "notes.db")
    store.create(body="a plain note, nothing tickable")
    store.create(body="## To do\n\n- [ ] one\n- [x] two")
    store.create(body="* [x] star bullet also counts")
    hits = store.view("checklists")
    assert len(hits) == 2
    assert all("[ ]" in n.body or "[x]" in n.body for n in hits)


def test_checklist_anchor_links_point_at_the_right_lines():
    from pcassistant.ui import notes_panel
    source = "## To do\n\n- [ ] one\n- [x] two"
    out = notes_panel._link_checkboxes("<ul><li>[ ] one</li><li>[x] two</li></ul>", source)
    assert 'href="todo:2"' in out
    assert 'href="todo:3"' in out
    assert "[ ]" in out and "[x]" in out
