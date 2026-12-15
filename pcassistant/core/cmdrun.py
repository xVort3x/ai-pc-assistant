"""Run Windows commands from the launcher.

Typing a command name (``ipconfig``, ``ping example.com``, ``dir``) offers a row that runs it
in a new console window.  Read-only diagnostics run straight away; anything that could change
the system asks first, through the same "Run Anyway" dialog as every other executable.
"""
from __future__ import annotations

import logging
import subprocess
import sys
from dataclasses import dataclass

log = logging.getLogger(__name__)

NEW_CONSOLE = getattr(subprocess, "CREATE_NEW_CONSOLE", 0)


@dataclass(frozen=True)
class CmdSpec:
    name: str
    description: str
    safe: bool = False        # read-only: runs without asking
    builtin: bool = False     # a cmd.exe builtin (dir, echo, ver, ...)


def _c(name: str, description: str, safe: bool = False, builtin: bool = False) -> CmdSpec:
    return CmdSpec(name, description, safe, builtin)


# The catalogue. "safe" means the command only *reads* state: it cannot change the machine.
CATALOGUE: dict[str, CmdSpec] = {
    s.name: s for s in (
        # --- diagnostics that cannot change anything
        _c("ipconfig", "Show the network configuration", safe=True),
        _c("ping", "Ping a host", safe=True),
        _c("tracert", "Trace the route to a host", safe=True),
        _c("pathping", "Ping with path tracing", safe=True),
        _c("nslookup", "Look up a DNS name", safe=True),
        _c("netstat", "Show network connections", safe=True),
        _c("systeminfo", "Show system information", safe=True),
        _c("whoami", "Show the current user", safe=True),
        _c("hostname", "Show the computer name", safe=True),
        _c("ver", "Show the Windows version", safe=True, builtin=True),
        _c("echo", "Print text", safe=True, builtin=True),
        _c("dir", "List a folder", safe=True, builtin=True),
        _c("tree", "Show a folder tree", safe=True, builtin=True),
        _c("tasklist", "List running programs", safe=True),
        _c("arp", "Show the ARP table", safe=True),
        _c("driverquery", "List installed drivers", safe=True),
        _c("nltest", "Test a domain controller", safe=True),
        _c("date", "Show the date", safe=True, builtin=True),
        _c("time", "Show the time", safe=True, builtin=True),
        # --- everyday commands: they can change things, so they ask first
        _c("taskkill", "End a running program"),
        _c("cmd", "Open a command prompt", builtin=True),
        _c("powershell", "Open PowerShell", builtin=True),
        _c("pwsh", "Open PowerShell 7"),
        _c("explorer", "Open File Explorer"),
        _c("notepad", "Open Notepad"),
        _c("calc", "Open Calculator"),
        _c("mspaint", "Open Paint"),
        _c("control", "Open Control Panel"),
        _c("msconfig", "Open system configuration"),
        _c("services", "Open the Services console"),
        _c("eventvwr", "Open Event Viewer"),
        _c("taskmgr", "Open Task Manager"),
        _c("devmgmt", "Open Device Manager"),
        _c("diskmgmt", "Open Disk Management"),
        _c("compmgmt", "Open Computer Management"),
        _c("certmgr", "Open the Certificate Manager"),
        _c("perfmon", "Open Performance Monitor"),
        _c("dxdiag", "Run the DirectX diagnostic"),
        _c("shutdown", "Shut down or restart Windows"),
        _c("sfc", "Check and repair system files"),
        _c("chkdsk", "Check a disk"),
        _c("diskpart", "Open the disk partitioning tool"),
        _c("format", "Format a drive"),
        _c("del", "Delete files"),
        _c("rmdir", "Remove a folder"),
        _c("mkdir", "Create a folder"),
        _c("copy", "Copy files"),
        _c("move", "Move files"),
        _c("attrib", "Change file attributes"),
        _c("sc", "Query or control a service"),
        _c("net", "Manage network resources"),
        _c("reg", "Edit the registry"),
        _c("bcdedit", "Edit the boot configuration"),
        _c("gpupdate", "Refresh Group Policy"),
        _c("curl", "Download or send data"),
        _c("git", "Run a Git command"),
        _c("npm", "Run an npm command"),
        _c("python", "Run Python"),
        _c("node", "Run Node.js"),
        _c("code", "Open Visual Studio Code"),
        _c("mmc", "Open a management console"),
        _c("rundll32", "Run a DLL function"),
    )
}

# "run cmd", "cmd ...", "> ..." → run anything at all.
PREFIXES: tuple[str, ...] = ("run ", "cmd ", "exec ", "shell ", "> ")


def lookup(line: str) -> CmdSpec | None:
    """The catalogue entry for a command line, if the first word is a known command."""
    first = (line or "").strip().split(" ")[0].lower()
    return CATALOGUE.get(first)


def first_word(line: str) -> str:
    return (line or "").strip().split(" ")[0].lower() if (line or "").strip() else ""


def detect(query: str) -> tuple[str, CmdSpec | None] | None:
    """Recognise a command in the search box.

    Returns (command line, catalogue entry or None).  None means "this is not a command".
    """
    q = (query or "").strip()
    if not q or len(q) < 2:
        return None
    low = q.lower()
    for prefix in PREFIXES:
        if low.startswith(prefix):
            rest = q[len(prefix):].strip()
            return (rest, None) if rest else None
    word = first_word(q)
    if not word or not all(c.isalnum() or c in "._-" for c in word):
        return None
    spec = CATALOGUE.get(word)
    if spec is None:
        return None
    return q, spec


def run(line: str) -> tuple[bool, str]:
    """Run a command line in a new console window (the window stays open to read the output)."""
    if not line.strip():
        return False, "There's no command to run."
    try:
        subprocess.Popen(["cmd.exe", "/k", line], creationflags=NEW_CONSOLE, close_fds=True)
        return True, ""
    except OSError as exc:
        log.exception("command failed: %s", line)
        return False, f"Couldn't run that: {exc}"
