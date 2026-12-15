"""Per-row quick actions (Ctrl+K menu, details panel, shortcuts). Pure."""
from __future__ import annotations

import os
from dataclasses import dataclass

from .models import Kind, Result
from .textextract import TEXT_EXTS, ZIP_EXTS


@dataclass(frozen=True)
class ActionSpec:
    id: str
    label: str
    shortcut: str


OPEN = ActionSpec("open", "Open", "⏎")
# Same id as OPEN so the launcher's Enter handling is unchanged, but an AI prompt is
# "asked", not "opened". Used by the inline details pane and the Ctrl+K action menu.
ASK = ActionSpec("open", "Ask", "⏎")
RUN_ADMIN = ActionSpec("run_admin", "Run as administrator", "Ctrl+Shift+⏎")
REVEAL = ActionSpec("reveal", "Open file location", "Ctrl+Shift+E")
OPEN_WITH = ActionSpec("open_with", "Open with…", "")
COPY_PATH = ActionSpec("copy_path", "Copy path", "Ctrl+Shift+C")
COPY_NAME = ActionSpec("copy_name", "Copy file name", "")
COPY_URI = ActionSpec("copy_uri", "Copy file:// link", "")
CHECKSUM = ActionSpec("checksum", "Copy checksum (SHA-256)", "")
RENAME = ActionSpec("rename", "Rename…", "F2")
DUPLICATE = ActionSpec("duplicate", "Duplicate", "")
MOVE_TO = ActionSpec("move_to", "Move to folder…", "")
DELETE = ActionSpec("delete", "Delete (recoverable)", "Del")
NEW_FOLDER = ActionSpec("new_folder", "New folder here…", "")
NEW_FILE = ActionSpec("new_file", "New file here…", "")
PIN = ActionSpec("pin", "Pin to top", "Ctrl+D")
UNPIN = ActionSpec("unpin", "Unpin", "Ctrl+D")
REMOVE_RECENT = ActionSpec("remove_recent", "Remove from recents", "Ctrl+Shift+R")
ZIP = ActionSpec("zip", "Compress to ZIP", "")
EXTRACT = ActionSpec("extract", "Extract ZIP", "")
FOLDER_SIZE = ActionSpec("size", "Calculate size", "")
DUPLICATES = ActionSpec("dupes", "Find duplicates", "")
TERMINAL = ActionSpec("terminal", "Open terminal here", "")
ASK_SUMMARIZE = ActionSpec("ai_summarize", "Summarize with Gemini", "")
ASK_EXPLAIN = ActionSpec("ai_explain", "Explain with Gemini", "")
ASK_TRANSLATE = ActionSpec("ai_translate", "Translate with Gemini", "")
UNINSTALL = ActionSpec("uninstall", "Uninstall", "")
SET_SHORTCUT = ActionSpec("shortcut", "Assign a shortcut…", "Ctrl+Shift+S")
OPEN_IN_VSCODE = ActionSpec("open_in_vscode", "Open in VS Code", "")
OPEN_IN_TERMINAL = ActionSpec("open_in_terminal", "Open in a terminal", "")
COPY_RESULT = ActionSpec("copy_result", "Copy the result", "Ctrl+C")
SWITCH_DEVICE = ActionSpec("switch_device", "Use this output device", "")
FOCUS_WINDOW = ActionSpec("focus_window", "Switch to this window", "⏎")

_AI_ACTIONS = (ASK_SUMMARIZE, ASK_EXPLAIN, ASK_TRANSLATE)


def actions_for(r: Result, *, pinned: bool, is_recent: bool) -> list[ActionSpec]:
    if r.kind is Kind.INFO:
        return []
    if r.kind is Kind.QUICK:                # the row *is* the action (Copy result, ...)
        return []
    if r.kind is Kind.AI:
        return [ASK]
    if r.kind in (Kind.CALC, Kind.WEB):
        return [OPEN, SET_SHORTCUT] if r.kind is Kind.WEB else []
    if r.kind is Kind.FEATURE:
        return [OPEN, SET_SHORTCUT]         # every feature can get a key, inside or outside the launcher
    if r.kind is Kind.COMMAND:
        if r.action.value == "open_workspace":
            return [OPEN_IN_VSCODE, OPEN_IN_TERMINAL, REVEAL, COPY_PATH]
        if r.action.value == "switch_audio":
            return [SWITCH_DEVICE]
        if r.action.value == "run_shell":
            return [COPY_RESULT]
        return [OPEN]
    out = [OPEN]
    if r.kind in (Kind.APP, Kind.FILE):
        out.append(RUN_ADMIN)
    out += [REVEAL, COPY_PATH]
    if r.kind is Kind.FILE:
        out.append(OPEN_WITH)
    if r.kind in (Kind.APP, Kind.FILE, Kind.FOLDER):
        out += [COPY_NAME, COPY_URI]
    if r.kind is Kind.FOLDER:
        out += [FOLDER_SIZE, DUPLICATES, ZIP, TERMINAL, NEW_FOLDER, NEW_FILE, RENAME, DUPLICATE,
                MOVE_TO, DELETE]
    elif r.kind is Kind.FILE:
        ext = os.path.splitext(r.target)[1].lower().lstrip(".")
        if ext == "zip":
            out.append(EXTRACT)
        out.append(ZIP)
        out += [CHECKSUM, RENAME, DUPLICATE, MOVE_TO, DELETE]
        if ext in TEXT_EXTS or ext in ZIP_EXTS:
            out += list(_AI_ACTIONS)
    if r.kind in (Kind.APP, Kind.FILE):
        out.append(UNPIN if pinned else PIN)
    if r.kind is Kind.APP:
        out.append(UNINSTALL)
    if r.kind in (Kind.APP, Kind.FILE, Kind.FOLDER):
        out.append(SET_SHORTCUT)            # apps, documents and folders can all get a key
    if is_recent:
        out.append(REMOVE_RECENT)
    return out
