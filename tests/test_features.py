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


def test_name_tiers():
    calc = features.get("calculator")
    trans = features.get("translator")
    assert features.name_tier("calculator", calc) == features.EXACT_SCORE
    assert features.name_tier("Calculator", calc) == features.EXACT_SCORE
    assert features.name_tier("calcul", calc) == features.PREFIX_SCORE     # on the way while typing
    assert features.name_tier("calc", calc) == features.EXACT_SCORE        # ...and "calc" is itself a keyword
    assert features.name_tier("maths", calc) == features.EXACT_SCORE      # keyword counts as a name
    assert features.name_tier("translator", trans) == features.EXACT_SCORE
    assert features.name_tier("code", calc) == 0.0                        # fuzzy mention only
    assert features.name_tier("c", calc) == 0.0


def test_feature_beats_a_same_named_app_in_the_router():
    from pcassistant.core.models import ActionType, Kind, Result, SearchContext
    from pcassistant.core.plugin_api import Plugin
    from pcassistant.core.router import Router
    from pcassistant.plugins.features import FeaturesPlugin

    class FakeApps(Plugin):
        name = "app_launcher"
        def search(self, query, ctx):
            if "calcul" in query.casefold() or "code" in query.casefold():
                name = "Calculator" if "calcul" in query.casefold() else "Code Blocks"
                return [Result(title=name, kind=Kind.APP, action=ActionType.LAUNCH,
                               target=name.lower(), score=100.0)]
            return []

    router = Router([FakeApps(), FeaturesPlugin()])
    top = router.search("calculator", SearchContext())[0]
    assert top.kind is Kind.FEATURE and top.target == "calculator"
    top = router.search("calc", SearchContext())[0]
    assert top.kind is Kind.FEATURE and top.target == "calculator"
    top = router.search("code", SearchContext())[0]
    assert top.kind is Kind.APP and top.title == "Code Blocks"
