"""Turn plain English into a command line, with Gemini.

The command is *never* run straight away: the row it produces goes through the
same confirmation dialog as any other executable, and the exact command line is
shown before the user agrees to it.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

SHELL_PROMPT = (
    "You turn a request into ONE command line for Windows PowerShell. "
    "Reply with the command only: no explanation, no quotes around it, no code fences, "
    "no preamble. Use cmdlets and paths that work on Windows 11. "
    "If the request needs several steps, chain them with ';' or use a pipeline. "
    "Never write something destructive unless the request clearly asks for it."
)


@dataclass(frozen=True)
class ShellPlan:
    """A command line Gemini wrote, ready to be shown to the user."""

    command: str
    explanation: str = ""

    @property
    def ok(self) -> bool:
        return bool(self.command.strip())


# The commands that must never be produced, whatever the request says.
_FORBIDDEN = re.compile(
    r"\b(format|diskpart|bcdedit|vssadmin\s+delete|cipher\s+/w|rd\s+/s\s+/q|"
    r"remove-item\b.*-recurse|del\s+/[sqf]|rmdir\s+/s|takeown|icacls\b.*/grant)\b",
    re.I)


def is_safe(command: str) -> bool:
    """A second line of defence: the command must not be obviously destructive."""
    return not bool(_FORBIDDEN.search(command or ""))


def clean(text: str) -> str:
    """Pull the command out of Gemini's answer."""
    raw = (text or "").strip()
    if not raw:
        return ""
    # Unwrap a fenced block if there is one.
    if raw.startswith("```"):
        lines = raw.splitlines()
        lines = [l for l in lines if not l.strip().startswith("```")]
        raw = "\n".join(lines).strip()
    # Take the first line that looks like a command.
    for line in raw.splitlines():
        line = line.strip()
        if not line:
            continue
        if line.lower().startswith(("powershell", "cmd /c", "pwsh ")):
            line = re.sub(r"^(powershell|pwsh|cmd\s*/c)\s*(-command\s+)?", "", line, flags=re.I).strip()
        if line:
            return line
    return ""


def plan_from_text(text: str) -> ShellPlan:
    """Turn Gemini's answer into a command plan."""
    command = clean(text)
    if not command:
        return ShellPlan("", "Gemini did not return a command.")
    if not is_safe(command):
        return ShellPlan("", "That command could destroy data, so it was not offered.")
    return ShellPlan(command)
