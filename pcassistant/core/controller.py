"""Enter handler. Every activation returns an Outcome, so 'nothing happens' cannot occur:
the UI must react to every status (close, toast, navigate, ask, settings, or stay open)."""
from __future__ import annotations

import logging
import os
from dataclasses import dataclass, field
from enum import Enum
from typing import Callable

from .launch_policy import LaunchDecision, LaunchPolicy, Verdict
from .launcher import Launcher
from .models import ActionType, Kind, Result
from .state import StateStore

log = logging.getLogger(__name__)


class Status(str, Enum):
    LAUNCHED = "launched"
    OPENED = "opened"
    COPIED = "copied"
    BROWSED = "browsed"
    ASK = "ask"
    SETTINGS = "settings"
    CANCELLED = "cancelled"
    DENIED = "denied"
    FAILED = "failed"
    TIMER = "timer"
    TOOLED = "tooled"
    NOTES = "notes"
    FEATURE = "feature"
    CALCULATOR = "calculator"


@dataclass(frozen=True)
class Outcome:
    status: Status
    message: str = ""
    decision: LaunchDecision | None = None
    data: dict = field(default_factory=dict)      # extra payload, e.g. the Ask mode


class ActivationController:
    def __init__(self, *, policy: LaunchPolicy, launcher: Launcher, state: StateStore,
                 clipboard: Callable[[str], None] = lambda text: None,
                 confirm: Callable[[Result, LaunchDecision], bool] = lambda r, d: False,
                 timers=None, tools: Callable[[str], tuple[bool, str]] | None = None):
        self.policy, self.launcher, self.state = policy, launcher, state
        self.clipboard, self.confirm = clipboard, confirm   # UI assigns real ones
        self.timers, self.tools = timers, tools             # optional: timers / folder utilities

    # ---------------------------------------------------------------- Enter
    def activate(self, result: Result, *, elevated: bool = False) -> Outcome:
        decision = self.policy.decide(result, elevated=elevated)
        if decision.verdict is Verdict.DENY:
            return Outcome(Status.DENIED, decision.reason, decision)

        act = result.action
        if act is ActionType.NOTHING:
            return Outcome(Status.CANCELLED, "", decision)
        if act is ActionType.BROWSE:
            self.state.record_open(result)
            return Outcome(Status.BROWSED, result.target, decision)
        if act is ActionType.ASK_AI:
            return Outcome(Status.ASK, result.target, decision, dict(result.details))
        if act is ActionType.OPEN_SETTINGS:
            return Outcome(Status.SETTINGS, "", decision)
        if act is ActionType.OPEN_FEATURE:
            return Outcome(Status.FEATURE, result.target, decision, dict(result.details))
        if act is ActionType.OPEN_NOTES:
            return Outcome(Status.NOTES, "", decision, {"note_id": result.target,
                                                       "new": bool(result.details.get("new"))})
        if act is ActionType.COPY_TEXT:
            self.clipboard(result.target)
            return Outcome(Status.COPIED, f"Copied {result.target}", decision)
        if act is ActionType.OPEN_CALCULATOR:            # the launcher's own calculator, seeded with the sum
            return Outcome(Status.CALCULATOR, result.target, decision)
        if act is ActionType.FORMAT_TEXT:            # base64 / JSON / JWT: the result is copied
            self.clipboard(result.target)
            return Outcome(Status.COPIED, "Copied the result", decision)
        if act is ActionType.ACTIVATE_WINDOW:
            try:
                hwnd = int(result.target)
            except (TypeError, ValueError):
                return Outcome(Status.FAILED, "That window could not be found.", decision)
            res = self.launcher.focus_window(hwnd)
            return Outcome(Status.LAUNCHED if res.ok else Status.FAILED, res.message, decision)
        if act is ActionType.SET_VOLUME:
            muted = result.details.get("muted")
            if muted is not None:
                res = self.launcher.set_muted(bool(muted))
                return Outcome(Status.LAUNCHED if res.ok else Status.FAILED, res.message, decision)
            try:
                level = int(result.details.get("level", result.target))
            except (TypeError, ValueError):
                level = 0
            res = self.launcher.set_volume(level)
            message = res.message or (f"Volume set to {level}%." if res.ok else "")
            return Outcome(Status.LAUNCHED if res.ok else Status.FAILED, message, decision)
        if act is ActionType.SWITCH_AUDIO:
            res = self.launcher.switch_audio_device(result.target)
            return Outcome(Status.LAUNCHED if res.ok else Status.FAILED, res.message, decision)
        if act is ActionType.OPEN_WORKSPACE:
            app = str(result.details.get("app") or "vscode")
            res = self.launcher.open_workspace(result.target, app)
            return Outcome(Status.LAUNCHED if res.ok else Status.FAILED, res.message, decision)
        if act is ActionType.OPEN_URL:
            res = self.launcher.open_url(result.target)
            return Outcome(Status.OPENED if res.ok else Status.FAILED,
                           res.message or ("" if res.ok else "Couldn't open the browser"), decision)

        if act is ActionType.OPEN_URI:
            res = self.launcher.open_uri(result.target)
            return Outcome(Status.OPENED if res.ok else Status.FAILED,
                           res.message or ("" if res.ok else "Couldn't open that settings page"), decision)

        if act is ActionType.TOOL:
            return self.run_tool(result.target)

        if act is ActionType.TIMER:
            try:
                seconds = int(result.details.get("seconds", 0))
            except (TypeError, ValueError):
                seconds = 0
            return self.add_timer(seconds, result.target)

        if decision.verdict is Verdict.CONFIRM:
            try:
                approved = bool(self.confirm(result, decision))
            except Exception:                      # fail closed
                log.exception("confirmation dialog failed")
                return Outcome(Status.FAILED, "Couldn't show the confirmation dialog, so nothing was run.", decision)
            if not approved:
                return Outcome(Status.CANCELLED, "", decision)

        if act is ActionType.KILL_PROCESS:
            res = self.launcher.kill_process(result.target)
            return Outcome(Status.LAUNCHED if res.ok else Status.FAILED, res.message, decision)

        if act is ActionType.SYSTEM_COMMAND:
            res = self.launcher.system_command(result.target)
            return Outcome(Status.LAUNCHED if res.ok else Status.FAILED, res.message, decision)

        if act is ActionType.RUN_COMMAND:
            res = self.launcher.run_command(result.target)
            return Outcome(Status.LAUNCHED if res.ok else Status.FAILED, res.message, decision)

        if act is ActionType.RUN_SHELL:                # a command Gemini wrote: always confirmed
            res = self.launcher.run_command(result.target)
            return Outcome(Status.LAUNCHED if res.ok else Status.FAILED, res.message, decision)

        res = self.launcher.launch(result.target, elevated=elevated)
        if not res.ok:
            return Outcome(Status.FAILED, res.message, decision)
        self.state.record_open(result)      # frecency: remember this was opened, whatever the verdict
        if decision.verdict is Verdict.LAUNCH_NOW:
            self.state.record_launch(result)       # recents only ever hold trusted launches
        return Outcome(Status.OPENED if decision.verdict is Verdict.OPEN else Status.LAUNCHED, "", decision)

    # ------------------------------------------------------- tools / timers
    def run_tool(self, target: str) -> Outcome:
        """Run a bounded local utility (zip/extract/size/dupes/terminal/battery report)."""
        if self.tools is None:
            return Outcome(Status.FAILED, "That tool isn't available.")
        try:
            ok, message = self.tools(target)
        except Exception as e:
            log.exception("tool failed: %s", target)
            return Outcome(Status.FAILED, f"That didn't work: {e}")
        if not ok:
            return Outcome(Status.FAILED, message)
        if target.partition(":")[0].casefold() in ("terminal", "battery_report"):
            return Outcome(Status.OPENED, message)
        return Outcome(Status.TOOLED, message)

    def run_tool_for(self, tool_id: str, result: Result) -> Outcome:
        """Run a tool against the file/folder behind a row."""
        path = self.resolve_path(result)
        if not path:
            return Outcome(Status.FAILED, "There's no file here.")
        return self.run_tool(f"{tool_id}:{path}")

    def add_timer(self, seconds: int, label: str = "") -> Outcome:
        if self.timers is None:
            return Outcome(Status.FAILED, "Timers are not available.")
        if seconds <= 0:
            return Outcome(Status.FAILED, "That timer is too short.")
        entry = self.timers.add(seconds, label)
        from .timers import format_seconds
        when = format_seconds(entry.seconds)
        message = f"Reminder in {when}  ·  {label}" if label else f"Timer  ·  {when}"
        return Outcome(Status.TIMER, message)

    # ------------------------------------------------------- quick actions
    def resolve_path(self, result: Result) -> str | None:
        """The real file/folder behind a row, or None (e.g. calculator rows, locked-down Store apps)."""
        if result.kind in (Kind.FILE, Kind.FOLDER):
            return result.target
        if result.kind is Kind.APP:
            t = result.target
            if t.lower().startswith("shell:"):
                return result.details.get("Path") or None      # MSIX install folder
            if t.lower().endswith(".lnk"):
                return self.launcher.backend.resolve_shortcut(t) or t
            return t
        return None

    def reveal(self, result: Result) -> Outcome:
        path = self.resolve_path(result)
        if not path:
            return Outcome(Status.FAILED, "There's no file location for this item.")
        res = self.launcher.reveal(path)
        if res.ok:
            self.state.record_open(result)
        return Outcome(Status.OPENED if res.ok else Status.FAILED, res.message)

    def copy_path(self, result: Result) -> Outcome:
        path = self.resolve_path(result) or (result.details.get("ID") if result.kind is Kind.APP else None)
        if not path:
            return Outcome(Status.FAILED, "There's no path to copy for this item.")
        self.clipboard(os.path.normpath(path) if not path.lower().startswith("shell:") and "!" not in path else path)
        self.state.record_open(result)
        return Outcome(Status.COPIED, "Path copied")

    def copy_name(self, result: Result) -> Outcome:
        """Just the file name (with its extension), not the whole path."""
        path = self.resolve_path(result) or (result.title if result.kind is Kind.APP else None)
        if not path:
            return Outcome(Status.FAILED, "There's no name to copy for this item.")
        name = os.path.basename(path.rstrip("\\/")) or path
        self.clipboard(name)
        return Outcome(Status.COPIED, "Name copied")

    def copy_uri(self, result: Result) -> Outcome:
        """The `file:///...` link: what a browser, a chat app or a shell takes."""
        from .filedit import file_uri
        path = self.resolve_path(result)
        if not path or path.lower().startswith("shell:"):
            return Outcome(Status.FAILED, "There's no file link for this item.")
        self.clipboard(file_uri(path))
        return Outcome(Status.COPIED, "File link copied")
