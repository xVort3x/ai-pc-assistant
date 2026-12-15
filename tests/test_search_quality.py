"""Phase 4: index exclusions and resetting the learned ranking."""
from __future__ import annotations

from pcassistant.core.ownindex import OwnIndex
from pcassistant.core.settings import Settings
from pcassistant.core.state import StateStore


def test_excluded_paths_are_never_indexed(tmp_path):
    root = tmp_path / "root"; root.mkdir()
    (root / "keep.txt").write_text("k", encoding="utf-8")
    skip = root / "skipme"; skip.mkdir()
    (skip / "gone.txt").write_text("g", encoding="utf-8")
    idx = OwnIndex(tmp_path / "ix.db", exclude=[str(skip)])
    idx.ensure(str(root))
    names = {row[0] for row in idx._db().execute("select name from files").fetchall()}
    assert "keep.txt" in names and "gone.txt" not in names


def test_settings_sanitize_index_exclusions():
    s = Settings(index_exclusions=["  C:\\x  ", "", "node_modules"]).sanitized()
    assert s.index_exclusions == ["C:\\x", "node_modules"]
    assert Settings(index_exclusions="nope").sanitized().index_exclusions == []


def test_reset_learning_clears_uses_but_keeps_recents(tmp_path):
    from pcassistant.core.models import ActionType, Kind, Result
    st = StateStore(tmp_path / "state.json")
    r = Result("x", Kind.APP, ActionType.LAUNCH, r"C:\x.exe")
    st.record_launch(r)
    assert st.uses(r.id)[0] >= 1 and st.recents()
    st.reset_learning()
    assert st.uses(r.id) == (0, "")
    assert st.recents()                     # recents are history, not a score
