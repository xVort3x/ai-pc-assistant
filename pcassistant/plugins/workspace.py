"""Open a project folder in an editor.

`projects` lists the Git repositories and code folders found in the user's
folders; Enter opens the chosen one in VS Code (or another editor).
"""
from __future__ import annotations

import os
import re
import threading

from ..core.models import ActionType, Kind, Result, SearchContext
from ..core.plugin_api import Plugin
from ..core.text import fuzzy_score
from ..core.workspace import EDITORS, Workspace, find_editors, scan

_TRIGGER = re.compile(r"^(?:project|projects|repo|repos|workspace|workspaces)\b\s*(?P<q>.*)$", re.I)
_BARE = {"project", "projects", "repo", "repos", "workspace", "workspaces"}


class WorkspacePlugin(Plugin):
    """Lists the projects on this machine."""

    name = "workspace"

    def __init__(self, roots: list[str] | None = None):
        self.roots = list(roots or [])
        self._workspaces: list[Workspace] = []
        self._scanned = False
        self._lock = threading.Lock()

    def _scan(self) -> list[Workspace]:
        """Scan once; the result is cached so typing stays fast."""
        with self._lock:
            if self._scanned:
                return self._workspaces
        found = scan(self.roots)
        with self._lock:
            self._workspaces = found
            self._scanned = True
        return found

    def rescan(self) -> None:
        with self._lock:
            self._scanned = False

    def search(self, query: str, ctx: SearchContext) -> list[Result]:
        q = (query or "").strip()
        m = _TRIGGER.match(q)
        if not m:
            return []
        needle = m.group("q").strip()
        if not needle and q.casefold() not in _BARE:
            return []

        workspaces = self._scan()
        if not workspaces:
            return [Result(title="No projects were found",
                           subtitle="Looked in " + ", ".join(os.path.basename(r.rstrip("\\/")) or r
                                                            for r in self.roots[:3]),
                           kind=Kind.INFO, action=ActionType.NOTHING, target="workspace:none",
                           score=700.0, details={"glyph": "folder"})]

        editors = find_editors()
        app = next((k for k in ("vscode", "cursor") if k in editors), "vscode")
        app_label = EDITORS.get(app, ("an editor",))[0]

        scored: list[tuple[float, Workspace]] = []
        for w in workspaces:
            if not needle:
                score = 60.0
            else:
                s = max((x for x in (fuzzy_score(needle, w.name), fuzzy_score(needle, w.path))
                         if x is not None), default=None)
                if s is None:
                    continue
                score = s
            scored.append((score, w))
        scored.sort(key=lambda t: -t[0])
        picked = scored[:10] if needle else scored[:10]

        out: list[Result] = []
        for i, (_score, w) in enumerate(picked):
            bits = [w.kind]
            if w.branch:
                bits.append(w.branch)
            bits.append(f"opens in {app_label}")
            out.append(Result(title=w.name, subtitle=" · ".join(bits), kind=Kind.FOLDER,
                              action=ActionType.OPEN_WORKSPACE, target=w.path,
                              badge="Project", score=900.0 - i * 0.1,
                              details={"Path": w.path, "app": app, "branch": w.branch,
                                       "glyph": "folder"}))
        return out
