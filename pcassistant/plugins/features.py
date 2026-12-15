"""The launcher's own features as searchable rows: "calculator", "translator", "clipboard"."""
from __future__ import annotations

from ..core import features
from ..core.models import ActionType, Kind, Result, SearchContext
from ..core.plugin_api import Plugin


class FeaturesPlugin(Plugin):
    """Makes every feature of the launcher findable by typing its name."""

    name = "features"
    # A feature is the safety net, not the answer: an app, file or window with the same name
    # always ranks above it, so "code" still opens Code Blocks before it offers Calculator.
    MAX_SCORE = 55.0

    def search(self, query: str, ctx: SearchContext) -> list[Result]:
        return [Result(title=f.title, subtitle=f.subtitle, kind=Kind.FEATURE,
                       action=ActionType.OPEN_FEATURE, target=f.id, badge="Feature",
                       score=min(score, self.MAX_SCORE), details={"glyph": f.glyph})
                for score, f in features.match(query)]

    def home(self, ctx: SearchContext) -> list[Result]:
        """Two of them on the empty home view: features are the part people never find."""
        return [Result(title=f.title, subtitle=f.subtitle, kind=Kind.FEATURE,
                       action=ActionType.OPEN_FEATURE, target=f.id, badge="Feature",
                       section="Features", details={"glyph": f.glyph})
                for f in (features.get("calculator"), features.get("translator"))
                if f is not None]
