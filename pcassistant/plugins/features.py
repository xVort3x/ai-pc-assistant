"""The launcher's own features as searchable rows: "calculator", "translator", "clipboard"."""
from __future__ import annotations

from ..core import features
from ..core.models import ActionType, Kind, Result, SearchContext
from ..core.plugin_api import Plugin


class FeaturesPlugin(Plugin):
    """Makes every feature of the launcher findable by typing its name."""

    name = "features"
    # Searching a feature BY NAME puts it first ("calculator" opens our Calculator,
    # ahead of the Windows app). A merely fuzzy mention stays a safety net below
    # real matches, so "code" still opens Code Blocks before it offers Calculator.
    MAX_SCORE = 55.0

    def search(self, query: str, ctx: SearchContext) -> list[Result]:
        out = []
        for score, f in features.match(query):
            tier = features.name_tier(query, f)
            out.append(Result(title=f.title, subtitle=f.subtitle, kind=Kind.FEATURE,
                              action=ActionType.OPEN_FEATURE, target=f.id, badge="Feature",
                              score=tier if tier else min(score, self.MAX_SCORE),
                              details={"glyph": f.glyph}))
        return out

    def home(self, ctx: SearchContext) -> list[Result]:
        """Two of them on the empty home view: features are the part people never find."""
        return [Result(title=f.title, subtitle=f.subtitle, kind=Kind.FEATURE,
                       action=ActionType.OPEN_FEATURE, target=f.id, badge="Feature",
                       section="Features", details={"glyph": f.glyph})
                for f in (features.get("calculator"), features.get("translator"))
                if f is not None]
