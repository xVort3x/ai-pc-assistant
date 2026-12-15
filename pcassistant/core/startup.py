"""Run-at-login via the per-user Run key (no admin rights, no scheduled task)."""
from __future__ import annotations

import logging
import os
import sys

log = logging.getLogger(__name__)
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
VALUE = "AIPCAssistant"


def startup_command(executable: str, main_script: str, frozen: bool = False) -> str:
    """The command line stored in the Run key. Uses pythonw.exe so no console window appears."""
    if frozen:
        return f'"{executable}"'
    exe = executable
    if exe.lower().endswith("python.exe"):
        exe = exe[:-len("python.exe")] + "pythonw.exe"
    return f'"{exe}" "{main_script}"'


def set_run_at_login(enabled: bool, *, executable: str | None = None, main_script: str | None = None) -> bool:
    if sys.platform != "win32":
        return False
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
            if enabled:
                script = main_script or os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "main.py"))
                cmd = startup_command(executable or sys.executable, script, bool(getattr(sys, "frozen", False)))
                winreg.SetValueEx(k, VALUE, 0, winreg.REG_SZ, cmd)
            else:
                try:
                    winreg.DeleteValue(k, VALUE)
                except FileNotFoundError:
                    pass
        return True
    except OSError:
        log.exception("couldn't update the startup entry")
        return False
