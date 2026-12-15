"""Phase 4: the file operations behind the action menu (rename, duplicate, move, trash+undo)."""
from __future__ import annotations

import os

import pytest

from pcassistant.core import filedit


def test_checksum_matches_hashlib(tmp_path):
    import hashlib
    path = tmp_path / "f.txt"
    path.write_bytes(b"hello" * 1000)
    assert filedit.checksum(str(path)) == hashlib.sha256(b"hello" * 1000).hexdigest()
    assert filedit.checksum(str(path), "md5") == hashlib.md5(b"hello" * 1000).hexdigest()


def test_file_uri_is_a_file_url(tmp_path):
    path = tmp_path / "a b.txt"
    path.write_text("x", encoding="utf-8")
    uri = filedit.file_uri(str(path))
    assert uri.startswith("file:///") and uri.endswith("a%20b.txt")


def test_rename_refuses_a_taken_name_and_works_otherwise(tmp_path):
    a = tmp_path / "a.txt"; a.write_text("a", encoding="utf-8")
    b = tmp_path / "b.txt"; b.write_text("b", encoding="utf-8")
    with pytest.raises(FileExistsError):
        filedit.rename(str(a), "b.txt")
    new = filedit.rename(str(a), "c.txt")
    assert os.path.basename(new) == "c.txt" and not a.exists() and os.path.exists(new)


def test_duplicate_leaves_both_copies(tmp_path):
    a = tmp_path / "a.txt"; a.write_text("content", encoding="utf-8")
    copy = filedit.duplicate(str(a))
    assert os.path.basename(copy) == "a - copy.txt"
    assert a.read_text(encoding="utf-8") == open(copy, encoding="utf-8").read() == "content"
    again = filedit.duplicate(str(a))
    assert os.path.basename(again) == "a - copy (2).txt"


def test_move_keeps_the_name_and_avoids_a_clash(tmp_path):
    src = tmp_path / "src"; src.mkdir()
    dest = tmp_path / "dest"; dest.mkdir()
    a = src / "a.txt"; a.write_text("1", encoding="utf-8")
    (dest / "a.txt").write_text("2", encoding="utf-8")
    moved = filedit.move(str(a), str(dest))
    assert os.path.basename(moved) == "a (2).txt" and not a.exists()


def test_new_folder_and_file_never_overwrite(tmp_path):
    first = filedit.new_folder(str(tmp_path), "New folder")
    second = filedit.new_folder(str(tmp_path), "New folder")
    assert first != second and os.path.isdir(second)
    f1 = filedit.new_file(str(tmp_path), "note.txt")
    f2 = filedit.new_file(str(tmp_path), "note.txt")
    assert f1 != f2 and os.path.exists(f2)


def test_trash_then_restore_round_trips(tmp_path):
    target = tmp_path / "keep.txt"; target.write_text("precious", encoding="utf-8")
    trash_root = tmp_path / "trash"
    entry = filedit.trash(str(target), str(trash_root))
    assert not target.exists() and os.path.exists(entry.stored)
    back = filedit.restore(entry)
    assert back == str(target) and target.read_text(encoding="utf-8") == "precious"
    assert not os.path.exists(entry.stored)


def test_restore_never_clobbers_a_new_file_with_the_same_name(tmp_path):
    target = tmp_path / "keep.txt"; target.write_text("old", encoding="utf-8")
    entry = filedit.trash(str(target), str(tmp_path / "trash"))
    target.write_text("new", encoding="utf-8")
    back = filedit.restore(entry)
    assert os.path.basename(back) == "keep (2).txt"
    assert target.read_text(encoding="utf-8") == "new"


def test_prune_trash_drops_old_entries_only(tmp_path):
    root = tmp_path / "trash"
    old = root / "old"; old.mkdir(parents=True)
    (old / "x").write_text("x", encoding="utf-8")
    fresh = root / "fresh"; fresh.mkdir()
    os.utime(old, (1, 1))
    assert filedit.prune_trash(str(root)) == 1
    assert fresh.exists() and not old.exists()


def test_trash_entry_json_round_trip():
    e = filedit.TrashEntry(r"C:\a\b.txt", r"C:\trash\1\b.txt", 5.0)
    assert filedit.TrashEntry.from_dict(e.to_dict()) == e
