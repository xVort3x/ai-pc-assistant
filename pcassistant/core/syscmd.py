"""System commands (lock, sleep, media keys, ...). Data table + OS execution; policy lives elsewhere."""
from __future__ import annotations

import os
import subprocess
import sys
from dataclasses import dataclass

NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


@dataclass(frozen=True)
class CommandSpec:
    id: str
    title: str
    description: str
    keywords: tuple[str, ...]
    glyph: str
    confirm: bool = False
    confirm_label: str = "Run Anyway"
    warning: str = ""


COMMANDS: dict[str, CommandSpec] = {c.id: c for c in (
    CommandSpec("lock", "Lock", "Lock this PC", ("lock screen", "lock pc", "lock computer"), "lock"),
    CommandSpec("sleep", "Sleep", "Put this PC to sleep", ("suspend",), "moon"),
    CommandSpec("restart", "Restart", "Restart this PC", ("reboot",), "refresh", True, "Restart",
                "This will close every open app and restart your PC. Unsaved work will be lost."),
    CommandSpec("shutdown", "Shut Down", "Shut down this PC", ("power off", "turn off", "poweroff"), "power", True, "Shut Down",
                "This will close every open app and shut down your PC. Unsaved work will be lost."),
    CommandSpec("signout", "Sign Out", "Sign out of Windows", ("log off", "logoff", "log out", "logout"), "signout", True, "Sign Out",
                "This will close your apps and sign you out. Unsaved work will be lost."),
    CommandSpec("empty_recycle_bin", "Empty Recycle Bin", "Permanently delete everything in the Recycle Bin",
                ("trash", "bin", "recycle", "empty trash"), "trash", True, "Empty Recycle Bin",
                "Everything in the Recycle Bin will be permanently deleted. This can't be undone."),
    CommandSpec("dark_mode", "Toggle Dark Mode", "Switch Windows between light and dark theme",
                ("light mode", "theme", "night mode", "appearance"), "sun"),
    # ---- media keys (no confirmation: they are trivially reversible)
    CommandSpec("play_pause", "Play / Pause", "Play or pause the current media", ("play", "pause", "resume", "media"), "play"),
    CommandSpec("next_track", "Next Track", "Skip to the next song", ("next song", "skip track", "next"), "next"),
    CommandSpec("prev_track", "Previous Track", "Go back to the previous song", ("previous song", "previous track", "prev"), "prev"),
    CommandSpec("mute", "Mute", "Mute or unmute the volume", ("mute volume", "unmute", "silence"), "mute"),
    CommandSpec("volume_up", "Volume Up", "Turn the volume up", ("louder", "increase volume", "turn up volume"), "volume_up"),
    CommandSpec("volume_down", "Volume Down", "Turn the volume down", ("quieter", "decrease volume", "turn down volume"),
                "volume_down"),
    # ---- system utilities
    CommandSpec("flush_dns", "Flush DNS", "Clear the DNS cache", ("clear dns", "dns cache", "fix dns"), "refresh"),
    CommandSpec("restart_explorer", "Restart Explorer", "Restart the Windows shell (taskbar / desktop)",
                ("restart taskbar", "fix taskbar", "explorer"), "refresh"),
    CommandSpec("task_manager", "Task Manager", "Open Task Manager", ("taskmgr", "processes", "performance"), "chart"),
    CommandSpec("battery_report", "Battery Report", "Generate a battery health report",
                ("battery health", "battery usage"), "battery"),
    CommandSpec("high_contrast", "High Contrast", "Toggle Windows high contrast theme",
                ("contrast", "high contrast", "accessibility contrast"), "sun"),
    CommandSpec("color_filters", "Color Filters", "Open Windows color filters (color blindness support)",
                ("color filter", "colorblind", "colour filter"), "image"),
    CommandSpec("magnifier", "Magnifier", "Open Windows Magnifier", ("magnify", "zoom screen", "screen zoom"), "search"),
    CommandSpec("narrator", "Narrator", "Start Windows Narrator", ("screen reader", "narrator", "read aloud"), "play"),
    CommandSpec("on_screen_keyboard", "On-Screen Keyboard", "Open the on-screen keyboard", ("osk", "virtual keyboard", "touch keyboard"), "keyboard"),
    CommandSpec("text_size", "Text Size", "Open Windows text size settings", ("font size", "text scaling", "make text bigger"), "gear"),
    CommandSpec("screenshot", "Screenshot", "Open the Snipping Tool to take a screenshot", ("snip", "screen capture", "print screen"), "image"),
    CommandSpec("sticky_keys", "Sticky Keys", "Open Sticky Keys settings", ("sticky keys", "sticky"), "keyboard"),
)}
CONFIRM_COMMANDS = frozenset(c.id for c in COMMANDS.values() if c.confirm)

_PS_SLEEP = ("Add-Type -AssemblyName System.Windows.Forms; "
             "[System.Windows.Forms.Application]::SetSuspendState('Suspend',$false,$false)")
ARGV: dict[str, list[str]] = {
    "lock": ["rundll32.exe", "user32.dll,LockWorkStation"],
    "sleep": ["powershell.exe", "-NoProfile", "-Command", _PS_SLEEP],
    "restart": ["shutdown.exe", "/r", "/t", "0"],
    "shutdown": ["shutdown.exe", "/s", "/t", "0"],
    "signout": ["shutdown.exe", "/l"],
    "flush_dns": ["ipconfig.exe", "/flushdns"],
    "task_manager": ["taskmgr.exe"],
    "magnifier": ["magnify.exe"],
    "narrator": ["Narrator.exe"],
    "on_screen_keyboard": ["osk.exe"],
    "screenshot": ["SnippingTool.exe"],
}
MEDIA_KEYS: dict[str, int] = {
    "play_pause": 0xB3, "next_track": 0xB0, "prev_track": 0xB1,
    "mute": 0xAD, "volume_up": 0xAF, "volume_down": 0xAE,
}
PERSONALIZE_KEY = r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize"


def run_command(cmd_id: str) -> None:
    """Execute on Windows. Raises on failure so the launcher can report it."""
    if cmd_id in MEDIA_KEYS:
        _send_media_key(MEDIA_KEYS[cmd_id])
    elif cmd_id in ARGV:
        subprocess.Popen(ARGV[cmd_id], creationflags=NO_WINDOW)
    elif cmd_id == "empty_recycle_bin":
        import ctypes
        # SHERB_NOCONFIRMATION | SHERB_NOPROGRESSUI | SHERB_NOSOUND (our own dialog already confirmed)
        hr = ctypes.windll.shell32.SHEmptyRecycleBinW(None, None, 0x7)  # type: ignore[attr-defined]
        if hr not in (0, 0x8000FFFF):   # S_OK; E_UNEXPECTED is returned when the bin is already empty
            raise OSError(f"Recycle Bin could not be emptied (0x{hr & 0xFFFFFFFF:08X})")
    elif cmd_id == "dark_mode":
        _toggle_dark_mode()
    elif cmd_id == "restart_explorer":
        _restart_explorer()
    elif cmd_id == "battery_report":
        from .foldertools import battery_report
        path = battery_report()
        if hasattr(os, "startfile"):
            os.startfile(path)  # type: ignore[attr-defined]
    elif cmd_id in ("high_contrast", "color_filters", "text_size", "sticky_keys"):
        uri = {"high_contrast": "ms-settings:easeofaccess-highcontrast",
               "color_filters": "ms-settings:easeofaccess-colorfilter",
               "text_size": "ms-settings:easeofaccess-display",
               "sticky_keys": "ms-settings:easeofaccess-keyboard"}[cmd_id]
        if hasattr(os, "startfile"):
            os.startfile(uri)  # type: ignore[attr-defined]
    else:
        raise ValueError(f"unknown command {cmd_id}")


def _send_media_key(vk: int) -> None:
    if sys.platform != "win32":
        raise OSError("Media keys only work on Windows")
    import ctypes
    KEYEVENTF_KEYUP = 0x0002
    user32 = ctypes.windll.user32  # type: ignore[attr-defined]
    user32.keybd_event(vk, 0, 0, 0)
    user32.keybd_event(vk, 0, KEYEVENTF_KEYUP, 0)


def _restart_explorer() -> None:
    if sys.platform != "win32":
        raise OSError("Restarting Explorer only works on Windows")
    subprocess.run(["taskkill.exe", "/f", "/im", "explorer.exe"], capture_output=True, timeout=10,
                   creationflags=NO_WINDOW)
    # Windows usually restarts the shell automatically; start it again in case it didn't.
    subprocess.Popen(["explorer.exe"], creationflags=NO_WINDOW)


def _toggle_dark_mode() -> None:
    if sys.platform != "win32":
        raise OSError("Dark mode toggle only works on Windows")
    import ctypes
    import winreg
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, PERSONALIZE_KEY, 0, winreg.KEY_READ | winreg.KEY_SET_VALUE) as k:
        light = winreg.QueryValueEx(k, "AppsUseLightTheme")[0]
        new = 0 if light else 1
        winreg.SetValueEx(k, "AppsUseLightTheme", 0, winreg.REG_DWORD, new)
        winreg.SetValueEx(k, "SystemUsesLightTheme", 0, winreg.REG_DWORD, new)
    # tell running apps the theme changed
    HWND_BROADCAST, WM_SETTINGCHANGE, SMTO_ABORTIFHUNG = 0xFFFF, 0x001A, 0x0002
    ctypes.windll.user32.SendMessageTimeoutW(HWND_BROADCAST, WM_SETTINGCHANGE, 0, "ImmersiveColorSet",
                                             SMTO_ABORTIFHUNG, 2000, None)  # type: ignore[attr-defined]
