"""Data model shared by core, plugins and UI. Qt-free."""
from __future__ import annotations

from dataclasses import dataclass, field, asdict
from enum import Enum


class ActionType(str, Enum):
    LAUNCH = "launch"          # start a launchable (app, pinned item)
    OPEN_PATH = "open_path"    # open a file/folder with the default handler
    BROWSE = "browse"          # navigate into a folder inside the launcher
    COPY_TEXT = "copy_text"    # copy `target` to the clipboard
    OPEN_URL = "open_url"      # open an http(s) URL in the browser
    SYSTEM_COMMAND = "system_command"  # lock / sleep / restart ... (target = command id)
    ASK_AI = "ask_ai"          # stream an answer inline (target = the question)
    OPEN_SETTINGS = "open_settings"
    NOTHING = "nothing"        # informational row: Enter does nothing
    KILL_PROCESS = "kill_process"  # force-close every process of an image name (target = e.g. chrome.exe)
    OPEN_URI = "open_uri"      # open a trusted protocol URI such as ms-settings:bluetooth
    TOOL = "tool"              # run a local utility (zip/extract/size/terminal/battery report)
    TIMER = "timer"            # start a countdown/reminder (target = label, details["seconds"])
    RUN_COMMAND = "run_command"  # run a Windows command line the user typed (target = the line)
    OPEN_NOTES = "open_notes"    # open the Notes window (target = note id, "" for the list)
    ACTIVATE_WINDOW = "activate_window"  # focus an open window (target = hwnd)
    SET_VOLUME = "set_volume"  # change the system volume (details["level"] 0-100) / mute
    SWITCH_AUDIO = "switch_audio"  # make another output device the default (target = device id)
    OPEN_WORKSPACE = "open_workspace"  # open a project folder in an editor (details["app"])
    FORMAT_TEXT = "format_text"  # transform text (base64/json/jwt) and copy the result
    RUN_SHELL = "run_shell"    # run a command Gemini wrote from plain English (always confirmed)
    OPEN_CALCULATOR = "open_calculator"   # open the Windows Calculator with the result
    OPEN_FEATURE = "open_feature"        # open one of the launcher's own features (target = feature id)


class Kind(str, Enum):
    APP = "app"
    FILE = "file"
    FOLDER = "folder"
    CALC = "calc"
    WEB = "web"
    COMMAND = "command"
    AI = "ai"
    INFO = "info"              # a message row ("No files contain ...")
    CLIPBOARD = "clipboard"    # an entry from clipboard history
    QUICK = "quick"            # a quick action row (Copy result, Open in Calculator)
    FEATURE = "feature"        # one of the launcher's own surfaces (Calculator, Translator, ...)


class Mode(str, Enum):
    APPS = "apps"
    FILES = "files"


@dataclass(frozen=True)
class Result:
    """One row in the launcher.

    `source_plugin` is stamped by the Router, never trusted from a plugin:
    the trust policy keys off it.
    """
    title: str
    kind: Kind
    action: ActionType
    target: str
    subtitle: str = ""
    badge: str = ""            # right-hand label, e.g. "Application", "Store app"
    section: str = ""          # home-view header: Pinned / Recent / Suggestions
    score: float = 0.0
    big_text: str = ""         # calculator result line
    details: dict = field(default_factory=dict)
    source_plugin: str = ""
    # A cache for `id`; it is not part of the row, so `replace()` must not carry it over.
    _id: str | None = field(default=None, compare=False, repr=False, init=False)

    @property
    def id(self) -> str:
        """A stable key for the row: the kind plus the lower-cased target.

        Cached, because the launcher asks for it repeatedly (once per state lookup and
        once per icon cache key) and the string is built from scratch every time.
        """
        cached = self._id
        if cached is None:
            cached = f"{self.kind.value}:{self.target.casefold()}"
            object.__setattr__(self, "_id", cached)
        return cached

    def to_dict(self) -> dict:
        d = asdict(self)
        d.pop("source_plugin", None)  # never persisted; re-stamped on load
        d.pop("_id", None)            # a cache, not part of the row
        d["kind"] = self.kind.value
        d["action"] = self.action.value
        return d

    @staticmethod
    def from_dict(d: dict) -> "Result":
        return Result(
            title=d["title"], kind=Kind(d["kind"]), action=ActionType(d["action"]),
            target=d["target"], subtitle=d.get("subtitle", ""), badge=d.get("badge", ""),
            section=d.get("section", ""), score=d.get("score", 0.0),
            big_text=d.get("big_text", ""), details=dict(d.get("details", {})),
        )


@dataclass
class SearchContext:
    mode: Mode = Mode.APPS
    directory: str = ""        # Files mode: folder being browsed / searched
    exts: tuple[str, ...] = ()   # only these file types ("pdf", "docx", ...)
    only_folders: bool = False   # only folders
    only_files: bool = False     # only files (no folders)
