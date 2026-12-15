from __future__ import annotations

from dataclasses import replace

from pcassistant.core.launcher import Backend
from pcassistant.core.models import ActionType, Kind, Result


def builtin_preview(services) -> None:
    """Force the built-in WebEngine preview window.

    The launcher normally hands files to the installed QuickLook app, which would make the
    preview tests depend on the machine. Tests that exercise the built-in window ask for it
    explicitly.
    """
    services.settings.update(replace(services.settings.value, preview_backend="webengine"))


class FakeBackend(Backend):
    """Records what would have happened. Nothing is ever executed in tests."""

    def __init__(self, existing: bool = True):
        self.calls: list[tuple] = []
        self.existing = existing
        self.shortcuts: dict[str, str] = {}

    def exists(self, path): return self.existing
    def startfile(self, path, cwd=None): self.calls.append(("startfile", path, cwd))
    def run(self, args, cwd, new_console): self.calls.append(("run", tuple(args), cwd, new_console))
    def runas(self, exe, params, cwd): self.calls.append(("runas", exe, params, cwd)); return True
    def open_url(self, url): self.calls.append(("url", url)); return True
    def open_uri(self, uri): self.calls.append(("uri", uri)); return True
    def system_command(self, cmd_id): self.calls.append(("cmd", cmd_id))
    def reveal(self, path): self.calls.append(("reveal", path))
    def resolve_shortcut(self, path): return self.shortcuts.get(path)
    def kill_process(self, image): self.calls.append(("kill", image))
    def run_command_line(self, line): self.calls.append(("runcmd", line)); return True, ""
    def focus_window(self, hwnd): self.calls.append(("focus", hwnd)); return True
    def set_volume(self, level): self.calls.append(("volume", level)); return True
    def set_muted(self, muted): self.calls.append(("mute", muted)); return True
    def switch_audio_device(self, device_id): self.calls.append(("audio", device_id)); return True
    def open_workspace(self, path, app): self.calls.append(("workspace", path, app)); return True


def res(target: str, source: str = "", kind: Kind = Kind.FILE, action: ActionType = ActionType.OPEN_PATH,
        title: str = "") -> Result:
    return Result(title=title or target, kind=kind, action=action, target=target, source_plugin=source)


def app(target: str, source: str = "app_launcher", title: str = "App") -> Result:
    return res(target, source, Kind.APP, ActionType.LAUNCH, title)


def command(cmd_id: str, source: str = "system_commands") -> Result:
    return Result(title=cmd_id, kind=Kind.COMMAND, action=ActionType.SYSTEM_COMMAND, target=cmd_id, source_plugin=source)
