"""Folder utilities in Files mode: size, ZIP, duplicate finder, terminal."""
from __future__ import annotations

import os

from ..core.models import ActionType, Kind, Mode, Result, SearchContext
from ..core.plugin_api import Plugin

TOOLS = {
    "size": ("Calculate folder size", "Measure how much disk space this folder uses", "disk",
             ("size", "how big", "disk usage", "space used", "space")),
    "zip": ("Compress to ZIP", "Create a .zip archive next to this folder", "zip",
            ("zip", "compress", "archive")),
    "dupes": ("Find duplicates", "Look for identical files in this folder", "list",
              ("duplicates", "dupes", "duplicate files", "same files")),
    "terminal": ("Open terminal here", "Open Windows Terminal in this folder", "terminal",
                 ("terminal", "cmd", "powershell", "command prompt", "shell")),
}


class FolderToolsPlugin(Plugin):
    name = "folder_tools"
    modes = frozenset({Mode.FILES})

    def search(self, query: str, ctx: SearchContext) -> list[Result]:
        q = query.strip().casefold()
        folder = ctx.directory
        if len(q) < 2 or not folder or not os.path.isdir(folder):
            return []
        out = []
        for tool_id, (title, subtitle, glyph, words) in TOOLS.items():
            if not any(q == w or w in q for w in words):
                continue
            out.append(Result(title=title, subtitle=f"{subtitle}  ·  {os.path.basename(folder) or folder}",
                              kind=Kind.COMMAND, action=ActionType.TOOL, target=f"{tool_id}:{folder}",
                              badge="Tool", score=120.0 - len(out), details={"glyph": glyph}))
        return out
