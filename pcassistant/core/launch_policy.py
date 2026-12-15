"""Trust policy. Pure and side-effect free: decides, never executes.

Level 1  Trusted launchable  (source is app_launcher / recent_apps / pinned_apps; configurable)
         -> LAUNCH_NOW, no confirmation.
Level 2  Ordinary file       -> OPEN with the default handler, no warning.
Level 3  Executable          -> CONFIRM ("Run Anyway") before anything runs.

Trust comes from where a result came from (stamped by the Router), not from
its extension: Chrome via app_launcher is Level 1, chrome.exe via file search
is Level 3.

System commands: restart / shut down / sign out / empty recycle bin always CONFIRM through the
same dialog; lock / sleep / dark mode run immediately. Only the `system_commands` plugin may issue them.
"""
from __future__ import annotations

import ntpath
import re
from dataclasses import dataclass
from enum import Enum, IntEnum

from .models import ActionType, Kind, Result
from .processes import is_killable
from .syscmd import COMMANDS, CONFIRM_COMMANDS
from . import cmdrun

TRUSTED_SOURCES = frozenset({"app_launcher", "recent_apps", "pinned_apps"})
COMMAND_SOURCE = "system_commands"
KILL_SOURCE = "process_killer"
INTENT_SOURCE = "intents"
TIMER_SOURCE = "timers"
RUN_SOURCE = "run_command"
TOOL_SOURCES = frozenset({INTENT_SOURCE, "folder_tools"})
TOOL_PREFIXES = frozenset({"zip", "extract", "size", "dupes", "terminal", "battery_report"})
TRUSTED_URI_SCHEMES = ("ms-settings:",)

# The plugins that own the new kinds of row.  Like every other source, the plugin
# name is stamped by the Router, so a plugin cannot claim to be one of these.
WINDOW_SOURCE = "window_switcher"
AUDIO_SOURCE = "audio_control"
WORKSPACE_SOURCE = "workspace"
ENCODING_SOURCE = "encoding"
BROWSER_SOURCE = "browser_history"
SHELL_SOURCE = "shell_ai"
FEATURE_SOURCE = "features"
TRIGGER_SOURCE = "triggers"

EXECUTABLE_EXTS = frozenset({
    ".exe", ".com", ".scr", ".bat", ".cmd", ".ps1", ".psm1", ".vbs", ".vbe",
    ".js", ".jse", ".wsf", ".wsh", ".hta", ".msi", ".msp", ".reg", ".py", ".pyw",
    ".jar", ".cpl", ".url", ".appx", ".msix", ".application", ".gadget",
})

SAFE_URL_SCHEMES = ("http://", "https://")


class TrustLevel(IntEnum):
    TRUSTED = 1
    ORDINARY = 2
    EXECUTABLE = 3


class Verdict(str, Enum):
    LAUNCH_NOW = "launch_now"
    OPEN = "open"
    CONFIRM = "confirm"
    PASSTHROUGH = "passthrough"   # copy / browse / url / ask / settings: no file is executed
    DENY = "deny"


@dataclass(frozen=True)
class LaunchDecision:
    verdict: Verdict
    level: TrustLevel | None
    reason: str = ""


def extension_of(target: str) -> str:
    """Lower-cased extension the way Windows resolves it (trailing dots/spaces ignored)."""
    name = ntpath.basename(target.rstrip("\\/")).rstrip(" .")
    return ntpath.splitext(name)[1].lower()


_URI_SCHEME = re.compile(r"^[a-z][a-z0-9+.\-]+:")   # 2+ chars, so drive letters like C: don't match


def _is_special_target(target: str) -> bool:
    """shell:, URI protocol handlers (ms-msdt:, file://), and UNC paths are never 'ordinary files'."""
    t = target.lower()
    return bool(_URI_SCHEME.match(t)) or "://" in t or t.startswith("\\\\")


class LaunchPolicy:
    def __init__(self, trusted_sources: frozenset[str] = TRUSTED_SOURCES,
                 executable_exts: frozenset[str] = EXECUTABLE_EXTS):
        self.trusted_sources = trusted_sources
        self.executable_exts = executable_exts

    def decide(self, result: Result, *, elevated: bool = False) -> LaunchDecision:
        act = result.action
        if act in (ActionType.COPY_TEXT, ActionType.BROWSE, ActionType.ASK_AI, ActionType.OPEN_SETTINGS, ActionType.NOTHING):
            return LaunchDecision(Verdict.PASSTHROUGH, None, "no file is executed")
        if act is ActionType.OPEN_NOTES:               # the notes window never executes anything
            return LaunchDecision(Verdict.PASSTHROUGH, None, "notes")
        if act is ActionType.OPEN_CALCULATOR:          # a known Windows app, not a file of ours
            return LaunchDecision(Verdict.PASSTHROUGH, None, "opens the Calculator")
        if act is ActionType.OPEN_FEATURE:             # a surface of the launcher itself
            if result.source_plugin not in (FEATURE_SOURCE, TRIGGER_SOURCE):
                return LaunchDecision(Verdict.DENY, None, "unknown or untrusted feature")
            return LaunchDecision(Verdict.PASSTHROUGH, None, "opens a launcher feature")
        if act is ActionType.ACTIVATE_WINDOW:          # focusing an open window changes nothing
            if result.source_plugin != WINDOW_SOURCE:
                return LaunchDecision(Verdict.DENY, None, "unknown or untrusted window")
            return LaunchDecision(Verdict.PASSTHROUGH, None, "focuses an open window")
        if act in (ActionType.SET_VOLUME, ActionType.SWITCH_AUDIO):
            if result.source_plugin != AUDIO_SOURCE:
                return LaunchDecision(Verdict.DENY, None, "unknown or untrusted audio command")
            return LaunchDecision(Verdict.PASSTHROUGH, None, "changes the sound settings")
        if act is ActionType.OPEN_WORKSPACE:
            if result.source_plugin != WORKSPACE_SOURCE:
                return LaunchDecision(Verdict.DENY, None, "unknown or untrusted workspace")
            return LaunchDecision(Verdict.PASSTHROUGH, None, "opens a project folder")
        if act is ActionType.FORMAT_TEXT:               # transforms text; the result is copied
            if result.source_plugin != ENCODING_SOURCE:
                return LaunchDecision(Verdict.DENY, None, "unknown or untrusted text format")
            return LaunchDecision(Verdict.PASSTHROUGH, None, "formats text")
        if act is ActionType.RUN_SHELL:                 # a command Gemini wrote from plain English
            if result.source_plugin != SHELL_SOURCE or result.kind is not Kind.COMMAND:
                return LaunchDecision(Verdict.DENY, None, "unknown or untrusted command")
            return LaunchDecision(Verdict.CONFIRM, TrustLevel.EXECUTABLE,
                                  "this command was written by an AI and will run on your PC")
        if act is ActionType.OPEN_URL:
            if result.target.lower().startswith(SAFE_URL_SCHEMES):
                return LaunchDecision(Verdict.PASSTHROUGH, None, "web link")
            return LaunchDecision(Verdict.DENY, None, "only http(s) links can be opened")

        if act is ActionType.SYSTEM_COMMAND:
            spec = COMMANDS.get(result.target)
            if spec is None or result.source_plugin not in (COMMAND_SOURCE, INTENT_SOURCE) or result.kind is not Kind.COMMAND:
                return LaunchDecision(Verdict.DENY, None, "unknown or untrusted system command")
            if result.target in CONFIRM_COMMANDS:
                return LaunchDecision(Verdict.CONFIRM, TrustLevel.EXECUTABLE, spec.warning or spec.description)
            return LaunchDecision(Verdict.PASSTHROUGH, None, spec.description)

        if act is ActionType.OPEN_URI:                 # settings deep links, only from the intent table
            if result.source_plugin != INTENT_SOURCE or not result.target.lower().startswith(TRUSTED_URI_SCHEMES):
                return LaunchDecision(Verdict.DENY, None, "only trusted settings links can be opened")
            return LaunchDecision(Verdict.PASSTHROUGH, None, "Windows settings page")

        if act is ActionType.TOOL:                     # bounded local utilities (zip/size/terminal/...)
            prefix = result.target.partition(":")[0].casefold()
            if result.source_plugin not in TOOL_SOURCES or prefix not in TOOL_PREFIXES:
                return LaunchDecision(Verdict.DENY, None, "unknown or untrusted tool")
            return LaunchDecision(Verdict.PASSTHROUGH, None, "local tool")

        if act is ActionType.TIMER:                    # countdowns only from the timers plugin
            if result.source_plugin != TIMER_SOURCE or result.kind is not Kind.COMMAND:
                return LaunchDecision(Verdict.DENY, None, "only timer rows can start a countdown")
            return LaunchDecision(Verdict.PASSTHROUGH, None, "countdown")

        if act is ActionType.RUN_COMMAND:             # a command line the user typed
            if result.source_plugin != RUN_SOURCE or result.kind is not Kind.COMMAND:
                return LaunchDecision(Verdict.DENY, None, "unknown or untrusted command")
            spec = cmdrun.lookup(result.target)
            if spec is not None and spec.safe:
                return LaunchDecision(Verdict.PASSTHROUGH, None, spec.description)
            return LaunchDecision(Verdict.CONFIRM, TrustLevel.EXECUTABLE,
                                  "this command can change your system")

        if act is ActionType.KILL_PROCESS:            # always confirmed, only from the process_killer plugin
            if result.source_plugin != KILL_SOURCE or result.kind is not Kind.COMMAND or not is_killable(result.target):
                return LaunchDecision(Verdict.DENY, None, "that process can't be closed from here")
            return LaunchDecision(Verdict.CONFIRM, TrustLevel.EXECUTABLE,
                                  "Force-closing apps can lose unsaved work")

        # LAUNCH / OPEN_PATH from here on.
        if elevated:
            return LaunchDecision(Verdict.CONFIRM, TrustLevel.EXECUTABLE,
                                  "Running as administrator always needs confirmation")

        if result.source_plugin == TRIGGER_SOURCE:
            # The user wrote this pattern and its target themselves in Settings, and typed the
            # bang-word to run it: that is the same intent as pressing Enter on a pinned app.
            return LaunchDecision(Verdict.LAUNCH_NOW, TrustLevel.TRUSTED, "a trigger you defined")

        if result.source_plugin in self.trusted_sources:
            return LaunchDecision(Verdict.LAUNCH_NOW, TrustLevel.TRUSTED,
                                  f"trusted source: {result.source_plugin}")

        if result.kind is Kind.FOLDER:
            return LaunchDecision(Verdict.OPEN, TrustLevel.ORDINARY, "folder")

        ext = extension_of(result.target)
        if ext in self.executable_exts:
            return LaunchDecision(Verdict.CONFIRM, TrustLevel.EXECUTABLE,
                                  f"{ext} files can run code")
        if _is_special_target(result.target):
            return LaunchDecision(Verdict.CONFIRM, TrustLevel.EXECUTABLE,
                                  "unrecognised target type")
        return LaunchDecision(Verdict.OPEN, TrustLevel.ORDINARY, "ordinary file")
