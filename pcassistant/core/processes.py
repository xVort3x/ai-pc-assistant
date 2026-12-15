"""Running-process listing and force-close (Windows `tasklist` / `taskkill`).

Processes are grouped by image name ("chrome.exe" x14) because that is how people think about them.
Core system processes are never offered and never killable, whatever a caller asks for.
"""
from __future__ import annotations

import csv
import io
import os
import re
import subprocess
import sys
from dataclasses import dataclass
from typing import Callable

NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
PROTECTED = frozenset({
    "system", "system idle process", "registry", "memory compression", "secure system", "smss.exe", "csrss.exe",
    "wininit.exe", "winlogon.exe", "services.exe", "lsass.exe", "lsm.exe", "svchost.exe", "dwm.exe", "fontdrvhost.exe",
    "sihost.exe", "taskhostw.exe", "ctfmon.exe", "audiodg.exe", "wudfhost.exe", "spoolsv.exe", "msmpeng.exe",
    "securityhealthservice.exe", "searchindexer.exe", "taskmgr.exe",
})
_IMAGE = re.compile(r"^[\w .+()\-]{1,64}\.exe$", re.I)


class ProcessError(Exception):
    pass


@dataclass(frozen=True)
class ProcGroup:
    image: str                 # chrome.exe
    count: int
    mem_kb: int

    @property
    def name(self) -> str:
        return friendly_name(self.image)

    @property
    def mem_label(self) -> str:
        mb = self.mem_kb / 1024
        return f"{mb / 1024:.1f} GB" if mb >= 1024 else f"{mb:.0f} MB"


def friendly_name(image: str) -> str:
    base = image[:-4] if image.lower().endswith(".exe") else image
    return base if any(c.isupper() for c in base) else base.replace("_", " ").replace("-", " ").title()


def is_killable(image: str) -> bool:
    return bool(_IMAGE.match(image)) and image.lower() not in PROTECTED


def parse_tasklist(text: str) -> list[ProcGroup]:
    """`tasklist /FO CSV /NH` rows: "chrome.exe","1234","Console","1","123,456 K" (memory text is localised)."""
    groups: dict[str, list[int]] = {}
    for row in csv.reader(io.StringIO(text)):
        if len(row) < 5 or not row[0]:
            continue
        digits = re.sub(r"\D", "", row[4])
        g = groups.setdefault(row[0], [0, 0])
        g[0] += 1
        g[1] += int(digits) if digits else 0
    return sorted((ProcGroup(k, v[0], v[1]) for k, v in groups.items() if is_killable(k)), key=lambda g: -g.mem_kb)


def list_processes(run: Callable = subprocess.run, platform: str = sys.platform) -> list[ProcGroup]:
    if platform != "win32":
        return []
    try:
        cp = run(["tasklist", "/FO", "CSV", "/NH"], capture_output=True, timeout=6, creationflags=NO_WINDOW)
        groups = parse_tasklist(cp.stdout.decode("utf-8", "replace") if isinstance(cp.stdout, bytes) else cp.stdout)
    except Exception:
        return []
    me = os.path.basename(sys.executable).lower()
    return [g for g in groups if g.image.lower() not in (me, "python.exe", "pythonw.exe", "py.exe")]


def kill_image(image: str, run: Callable = subprocess.run) -> None:
    """Force-close every process with this image name. Raises ProcessError with a readable message."""
    if not is_killable(image):
        raise ProcessError(f"{image} can't be closed from here.")
    try:
        cp = run(["taskkill", "/IM", image, "/F"], capture_output=True, timeout=10, creationflags=NO_WINDOW)
    except Exception as e:
        raise ProcessError(f"Couldn't run taskkill: {e}") from None
    if cp.returncode == 0:
        return
    if cp.returncode == 128:
        raise ProcessError(f"{friendly_name(image)} isn't running any more.")
    raise ProcessError(f"Couldn't close {friendly_name(image)}. It may need administrator rights.")
