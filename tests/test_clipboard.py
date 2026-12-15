"""Phase 2b: ClipItem fields, pins, filters."""
from __future__ import annotations

import json

from pcassistant.core.clipboard import ClipItem, ClipboardHistory


def test_item_round_trips_the_new_fields(tmp_path):
    h = ClipboardHistory(tmp_path / "c.json")
    h.add("hello", kind="text", source_app="Chrome")
    h.add("pic", kind="image", source_app="Snip")
    h.toggle_favorite("hello")
    h.toggle_pinned("hello")
    raw = json.loads((tmp_path / "c.json").read_text(encoding="utf-8"))
    e = next(x for x in raw if x["text"] == "hello")
    assert e["favorite"] is True and e["pinned"] is True
    assert e["kind"] == "text" and e["source_app"] == "Chrome"
    back = ClipboardHistory(tmp_path / "c.json")
    items = back.items()
    hello = next(x for x in items if x.text == "hello")
    assert hello.favorite is True and hello.pinned is True
    assert hello.kind == "text" and hello.source_app == "Chrome"


def test_old_files_load_with_defaults(tmp_path):
    path = tmp_path / "c.json"
    path.write_text(json.dumps([{"text": "old", "at": 1.0}]), encoding="utf-8")
    items = ClipboardHistory(path).items()
    assert len(items) == 1
    e = items[0]
    assert (e.pinned, e.favorite, e.kind, e.source_app) == (False, False, "text", "")


def test_pinned_entry_stays_on_top(tmp_path):
    h = ClipboardHistory(tmp_path / "c.json")
    h.add("one")
    h.add("two")
    h.toggle_pinned("two")
    texts = [e.text for e in h.items()]
    assert texts[0] == "two" and "one" in texts


def test_sensitive_and_exclude_hide_entries(tmp_path):
    h = ClipboardHistory(tmp_path / "c.json", sensitive=["secret"], exclude=["internal"])
    h.add("the secret is out")
    h.add("internal note")
    h.add("clean text")
    h.add("another clean")
    assert [e.text for e in h.filtered()] == ["another clean", "clean text"]
    assert h.add("a secret again") is False
    assert h.add("internal again") is False


def test_toggle_favorite_and_remove(tmp_path):
    h = ClipboardHistory(tmp_path / "c.json")
    h.add("a")
    h.add("b")
    assert h.toggle_favorite("a") is True
    assert next(e for e in h.items() if e.text == "a").favorite is True
    assert h.remove("a") is True
    assert [e.text for e in h.items()] == ["b"]


# ---------------------------------------------------------------- UI: chips + keys
def _qapp():
    import os
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


def test_panel_type_chip_filters_and_f_key_favourites(tmp_path):
    import pytest
    pytest.importorskip("PySide6")
    _qapp()
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from pcassistant.core.clipboard import ClipboardHistory
    from pcassistant.ui.clipboard_panel import ClipboardPanel

    h = ClipboardHistory(tmp_path / "c.json")
    h.add("hello world")
    h.add_image(str(tmp_path / "pic.png"), "screenshot")
    panel = ClipboardPanel(h)
    try:
        panel._set_kind("Image")
        assert [r.item.kind for r in panel._entries] == ["image"]
        panel._set_kind("All")
        panel._select(panel._entries[-1].item)      # the text entry, which is oldest
        QTest.keyClick(panel, Qt.Key.Key_F)
        assert next(e for e in h.items() if e.text == "hello world").favorite is True
        QTest.keyClick(panel, Qt.Key.Key_D)
        assert all(e.text != "hello world" for e in h.items())
    finally:
        panel.deleteLater()
