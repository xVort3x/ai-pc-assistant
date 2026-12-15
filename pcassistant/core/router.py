"""Fans a query out to plugins, stamps provenance, merges and de-duplicates."""
from __future__ import annotations

import logging
import threading
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from dataclasses import replace
from typing import Callable

from .models import Mode, Result, SearchContext
from .plugin_api import Plugin

log = logging.getLogger(__name__)
HOME_LIMITS = {"Pinned": 8, "Recent": 5, "Suggestions": 4}
MAX_RESULTS = 60


class Router:
    def __init__(self, plugins: list[Plugin], timeout: float = 1.0,
                 frecency: Callable[[str], float] | None = None):
        self.plugins = plugins
        self.timeout = timeout
        self.frecency = frecency          # optional boost by result id (state-backed)
        self._pool = ThreadPoolExecutor(max_workers=max(2, len(plugins)))

    @staticmethod
    def _stamp(plugin: Plugin, results: list[Result]) -> list[Result]:
        # Overwrites whatever the plugin claimed: a plugin can never grant itself trust.
        return [replace(r, source_plugin=plugin.name) for r in results]

    def _call(self, plugin: Plugin, method: str, *args) -> list[Result]:
        try:
            return self._stamp(plugin, list(getattr(plugin, method)(*args)))
        except Exception:
            log.exception("plugin %s.%s failed", plugin.name, method)
            return []

    def home(self, ctx: SearchContext,
             on_partial: Callable[[list[Result]], None] | None = None) -> list[Result]:
        seen: set[str] = set()
        out: list[Result] = []
        counts: dict[str, int] = {}
        for p in self.plugins:                       # plugin order == section order
            if ctx.mode not in p.modes:
                continue
            for r in self._call(p, "home", ctx):
                if r.id in seen or counts.get(r.section, 0) >= HOME_LIMITS.get(r.section, 8):
                    continue
                seen.add(r.id)
                counts[r.section] = counts.get(r.section, 0) + 1
                out.append(r)
        return out

    def _merge(self, groups: list[list[Result]]) -> list[Result]:
        """Merge plugin results: best score first, duplicates removed."""
        merged: list[Result] = []
        for group in groups:
            merged.extend(group)
        frecency = self.frecency
        if frecency is not None:
            # Applied once, after the backends merge and before dedup order is decided.
            boosted = []
            for r in merged:
                try:
                    boost = frecency(r.id)
                except Exception:
                    boost = 0.0
                boosted.append(replace(r, score=r.score + boost) if boost else r)
            merged = boosted
        merged.sort(key=lambda r: -r.score)          # stable
        seen: set[str] = set()
        out = []
        for r in merged:
            if r.id not in seen:
                seen.add(r.id)
                out.append(r)
        return out[:MAX_RESULTS]

    def search(self, query: str, ctx: SearchContext,
               on_partial: Callable[[list[Result]], None] | None = None) -> list[Result]:
        """Run every plugin and merge the results.

        When `on_partial` is given, the results are handed over as soon as each plugin
        finishes instead of all at once: a slow plugin (a file scan)
        must not hold back the app that was ready in a millisecond.  The final call
        always carries the complete set.
        """
        active = [p for p in self.plugins if ctx.mode in p.modes]
        futures = {self._pool.submit(self._call, p, "search", query, ctx): p for p in active}
        groups: list[list[Result]] = []
        if on_partial is None:
            done, _late = wait(futures, timeout=self.timeout)
            for f in done:
                groups.append(f.result())
            return self._merge(groups)

        pending = set(futures)
        while pending:
            done, pending = wait(pending, timeout=self.timeout, return_when=FIRST_COMPLETED)
            if not done:
                break                                # the slow ones missed the deadline
            for f in done:
                groups.append(f.result())
            try:
                on_partial(self._merge(groups))
            except Exception:
                log.exception("partial-results callback failed")
        return self._merge(groups)

    def reindex(self) -> None:
        for p in self.plugins:
            try:
                p.on_reindex()
            except Exception:
                log.exception("plugin %s reindex failed", p.name)
