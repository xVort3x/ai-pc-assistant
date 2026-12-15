"""Execution layer. Never decides policy: it runs what the controller tells it to.

Plans are built by a pure function so every file type can be tested without
executing anything.
"""
from __future__ import annotations

import logging
import os
import subprocess
import sys
import webbrowser
from dataclasses import dataclass

from .launch_policy import extension_of

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class LaunchPlan:
    kind: str                       # "startfile" | "run" | "runas"
    target: str = ""                # startfile: path; runas: executable
    args: tuple[str, ...] = ()      # run: full argv; runas: parameters
    cwd: str | None = None
    new_console: bool = False


@dataclass(frozen=True)
class LaunchResult:
    ok: bool
    message: str = ""


def _is_shell_target(t: str) -> bool:
    return t.lower().startswith("shell:")


def build_plan(target: str, *, elevated: bool = False, python_cmd: str = "py") -> LaunchPlan:
    """Map a target to how Windows should run it. Raises ValueError if impossible."""
    folder = os.path.dirname(target) or None
    ext = extension_of(target)

    if _is_shell_target(target):
        if elevated:
            raise ValueError("Store apps can't be run as administrator from here")
        return LaunchPlan("startfile", target)

    if ext == ".ps1":
        base = LaunchPlan("run", args=("powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass",
                                       "-NoExit", "-File", target), cwd=folder, new_console=True)
    elif ext == ".py":
        base = LaunchPlan("run", args=(python_cmd, target), cwd=folder, new_console=True)
    elif ext == ".pyw":
        base = LaunchPlan("run", args=("pyw" if python_cmd == "py" else python_cmd, target), cwd=folder)
    elif ext == ".msi":
        base = LaunchPlan("run", args=("msiexec", "/i", target), cwd=folder)
    elif ext == ".msp":
        base = LaunchPlan("run", args=("msiexec", "/p", target), cwd=folder)
    else:
        # .exe .lnk .bat .cmd .reg (Windows shows its own merge prompt) and ordinary files:
        # ShellExecute does exactly what a double-click does, and copes with odd paths.
        base = LaunchPlan("startfile", target, cwd=folder)

    if not elevated:
        return base
    if base.kind == "startfile":
        return LaunchPlan("runas", base.target, (), base.cwd)
    return LaunchPlan("runas", base.args[0], (subprocess.list2cmdline(list(base.args[1:])),), base.cwd)


class Backend:
    """OS side effects. Replace in tests."""

    def exists(self, path: str) -> bool: raise NotImplementedError
    def startfile(self, path: str, cwd: str | None = None) -> None: raise NotImplementedError
    def run(self, args: tuple[str, ...], cwd: str | None, new_console: bool) -> None: raise NotImplementedError
    def runas(self, exe: str, params: str, cwd: str | None) -> bool: raise NotImplementedError
    def open_url(self, url: str) -> bool: raise NotImplementedError
    def open_uri(self, uri: str) -> bool: raise NotImplementedError
    def system_command(self, cmd_id: str) -> None: raise NotImplementedError
    def reveal(self, path: str) -> None: raise NotImplementedError
    def resolve_shortcut(self, path: str) -> str | None: raise NotImplementedError
    def kill_process(self, image: str) -> None: raise NotImplementedError
    def run_command_line(self, line: str) -> tuple[bool, str]: raise NotImplementedError
    def focus_window(self, hwnd: int) -> bool: raise NotImplementedError
    def set_volume(self, level: int) -> bool: raise NotImplementedError
    def set_muted(self, muted: bool) -> bool: raise NotImplementedError
    def switch_audio_device(self, device_id: str) -> bool: raise NotImplementedError
    def open_workspace(self, path: str, app: str) -> bool: raise NotImplementedError


class SystemBackend(Backend):
    def exists(self, path: str) -> bool:
        return os.path.exists(path)

    def startfile(self, path: str, cwd: str | None = None) -> None:
        if hasattr(os, "startfile"):
            if cwd:
                try:
                    os.startfile(path, cwd=cwd)  # type: ignore[attr-defined]  # py>=3.11
                    return
                except TypeError:
                    pass
            os.startfile(path)  # type: ignore[attr-defined]
        else:  # dev convenience on non-Windows
            opener = "open" if sys.platform == "darwin" else "xdg-open"
            subprocess.Popen([opener, path])

    def run(self, args, cwd, new_console) -> None:
        flags = getattr(subprocess, "CREATE_NEW_CONSOLE", 0) if new_console else 0
        subprocess.Popen(list(args), cwd=cwd, creationflags=flags)

    def runas(self, exe: str, params: str, cwd: str | None) -> bool:
        import ctypes
        ret = ctypes.windll.shell32.ShellExecuteW(None, "runas", exe, params or None, cwd, 1)  # type: ignore[attr-defined]
        return ret > 32

    def open_url(self, url: str) -> bool:
        return webbrowser.open(url)

    def open_uri(self, uri: str) -> bool:
        """Open a protocol URI such as ms-settings:bluetooth through the shell."""
        if hasattr(os, "startfile"):
            os.startfile(uri)  # type: ignore[attr-defined]
            return True
        opener = "open" if sys.platform == "darwin" else "xdg-open"
        subprocess.Popen([opener, uri])
        return True

    def system_command(self, cmd_id: str) -> None:
        from .syscmd import run_command
        run_command(cmd_id)

    def reveal(self, path: str) -> None:
        """Show in Explorer. Explorer only selects the item; it never executes it."""
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        if os.path.isdir(path):
            subprocess.Popen(["explorer.exe", path], creationflags=flags)
        else:
            subprocess.Popen(["explorer.exe", "/select,", path], creationflags=flags)

    def kill_process(self, image: str) -> None:
        from .processes import kill_image
        kill_image(image)

    def run_command_line(self, line: str) -> tuple[bool, str]:
        """Run a command line in a new console window."""
        from . import cmdrun
        return cmdrun.run(line)

    def focus_window(self, hwnd: int) -> bool:
        from .windows import focus_window
        return focus_window(hwnd)

    def set_volume(self, level: int) -> bool:
        from .audio import set_volume
        return set_volume(level)

    def set_muted(self, muted: bool) -> bool:
        from .audio import set_muted
        return set_muted(muted)

    def switch_audio_device(self, device_id: str) -> bool:
        from .audio import switch_device
        return switch_device(device_id)

    def open_workspace(self, path: str, app: str) -> bool:
        """Open a project folder in an editor (VS Code, a terminal, ...)."""
        from .workspace import open_workspace
        return open_workspace(path, app)

    def resolve_shortcut(self, path: str) -> str | None:
        script = "(New-Object -ComObject WScript.Shell).CreateShortcut($env:PCASSIST_LNK).TargetPath"
        try:
            cp = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script],
                                capture_output=True, text=True, timeout=6,
                                env=dict(os.environ, PCASSIST_LNK=path),
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            out = cp.stdout.strip()
            return out or None
        except Exception:
            log.exception("couldn't resolve shortcut %s", path)
            return None


class Launcher:
    def __init__(self, backend: Backend | None = None):
        self.backend = backend or SystemBackend()

    def launch(self, target: str, *, elevated: bool = False) -> LaunchResult:
        try:
            plan = build_plan(target, elevated=elevated)
        except ValueError as e:
            return LaunchResult(False, str(e))
        if not _is_shell_target(target) and not self.backend.exists(target):
            return LaunchResult(False, f"Can't find {os.path.basename(target) or target}. It may have been moved or deleted.")
        try:
            if plan.kind == "startfile":
                self.backend.startfile(plan.target, plan.cwd)
            elif plan.kind == "run":
                self.backend.run(plan.args, plan.cwd, plan.new_console)
            else:
                if not self.backend.runas(plan.target, plan.args[0] if plan.args else "", plan.cwd):
                    return LaunchResult(False, "Administrator launch was cancelled or refused.")
            return LaunchResult(True)
        except Exception as e:  # surface every failure; Enter must never fail silently
            log.exception("launch failed: %s", target)
            return LaunchResult(False, f"Couldn't start it: {e}")

    def system_command(self, cmd_id: str) -> LaunchResult:
        try:
            self.backend.system_command(cmd_id)
            return LaunchResult(True)
        except Exception as e:
            log.exception("system command failed: %s", cmd_id)
            return LaunchResult(False, f"Couldn't run that command: {e}")

    def run_command(self, line: str) -> LaunchResult:
        """Run a command line the user typed in a new console window."""
        try:
            ok, message = self.backend.run_command_line(line)
            return LaunchResult(ok, message)
        except Exception as e:
            log.exception("command failed: %s", line)
            return LaunchResult(False, f"Couldn't run that: {e}")

    def kill_process(self, image: str) -> LaunchResult:
        from .processes import ProcessError, is_killable
        if not is_killable(image):                      # defence in depth: the policy already checked
            return LaunchResult(False, f"{image} can't be closed from here.")
        try:
            self.backend.kill_process(image)
            return LaunchResult(True)
        except ProcessError as e:
            return LaunchResult(False, str(e))
        except Exception as e:
            log.exception("kill failed: %s", image)
            return LaunchResult(False, f"Couldn't close it: {e}")

    def reveal(self, path: str) -> LaunchResult:
        if not self.backend.exists(path):
            return LaunchResult(False, f"Can't find {os.path.basename(path) or path}.")
        try:
            self.backend.reveal(path)
            return LaunchResult(True)
        except Exception as e:
            return LaunchResult(False, f"Couldn't open Explorer: {e}")

    def open_url(self, url: str) -> LaunchResult:
        try:
            ok = bool(self.backend.open_url(url))
            return LaunchResult(ok, "" if ok else "No browser accepted the link.")
        except Exception as e:
            return LaunchResult(False, f"Couldn't open the browser: {e}")

    def open_uri(self, uri: str) -> LaunchResult:
        try:
            ok = bool(self.backend.open_uri(uri))
            return LaunchResult(ok, "" if ok else "Windows didn't open that settings page.")
        except Exception as e:
            log.exception("open_uri failed: %s", uri)
            return LaunchResult(False, f"Couldn't open that settings page: {e}")

    def focus_window(self, hwnd: int) -> LaunchResult:
        try:
            ok = bool(self.backend.focus_window(hwnd))
            return LaunchResult(ok, "" if ok else "That window could not be focused.")
        except Exception as e:
            log.exception("focus_window failed: %s", hwnd)
            return LaunchResult(False, f"Couldn't switch to that window: {e}")

    def set_volume(self, level: int) -> LaunchResult:
        try:
            ok = bool(self.backend.set_volume(level))
            return LaunchResult(ok, "" if ok else "The volume could not be changed.")
        except Exception as e:
            log.exception("set_volume failed: %s", level)
            return LaunchResult(False, f"Couldn't change the volume: {e}")

    def set_muted(self, muted: bool) -> LaunchResult:
        try:
            ok = bool(self.backend.set_muted(muted))
            return LaunchResult(ok, "" if ok else "The sound could not be muted.")
        except Exception as e:
            log.exception("set_muted failed: %s", muted)
            return LaunchResult(False, f"Couldn't change the sound: {e}")

    def switch_audio_device(self, device_id: str) -> LaunchResult:
        try:
            ok = bool(self.backend.switch_audio_device(device_id))
            return LaunchResult(ok, "" if ok else "That audio device could not be selected.")
        except Exception as e:
            log.exception("switch_audio_device failed: %s", device_id)
            return LaunchResult(False, f"Couldn't switch the audio device: {e}")

    def open_workspace(self, path: str, app: str) -> LaunchResult:
        try:
            ok = bool(self.backend.open_workspace(path, app))
            return LaunchResult(ok, "" if ok else "That editor could not be opened.")
        except Exception as e:
            log.exception("open_workspace failed: %s", path)
            return LaunchResult(False, f"Couldn't open that project: {e}")
