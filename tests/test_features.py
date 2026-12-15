"""The feature registry: every launcher surface is findable and openable by name."""
from __future__ import annotations

from pcassistant.core import features


def test_typing_the_name_finds_the_feature():
    top = features.match("translator")
    assert top and top[0][1].id == "translator"


def test_keywords_are_as_findable_as_titles():
    assert features.match("dark mode")[0][1].id == "appearance"
    assert features.match("paste")[0][1].id == "clipboard"
    assert features.match("maths")[0][1].id == "calculator"


def test_one_letter_is_not_a_search():
    assert features.match("t") == []


def test_every_feature_opens_somewhere_real():
    known = {"panel", "query", "settings"}
    ids = features.ids()
    for f in features.FEATURES:
        how, arg = f.open
        assert how in known, f.id
        assert arg, f.id
        if how == "feature":                     # a feature never opens a feature: that would loop
            assert arg not in ids


def test_unknown_id_returns_none():
    assert features.get("nope") is None
    assert features.get("") is None
