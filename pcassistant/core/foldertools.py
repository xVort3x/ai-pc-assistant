"""Folder utilities: size, ZIP, extract, duplicate finder, open terminal, battery report.

All functions are bounded so a stray huge folder can't freeze the launcher.
"""
from __future__ import annotations

import hashlib
import os
import re
import subprocess
import sys
import tempfile
import zipfile
from dataclasses import dataclass

from .preview import human_size

NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
SKIP_DIRS = {"node_modules", "__pycache__", "$recycle.bin", "system volume information", ".git", "appdata",
             "windows", "program files", "program files (x86)", "programdata", ".venv", "venv"}
MAX_ENTRIES = 60_000
TIME_BUDGET = 2.0


@dataclass(frozen=True)
class FolderSize:
    path: str
    bytes: int
    files: int
    dirs: int
    truncated: bool = False

    @property
    def label(self) -> str:
        extra = " (partial)" if self.truncated else ""
        return f"{human_size(self.bytes)} · {self.files:,} files · {self.dirs:,} folders{extra}"


def folder_size(path: str, max_entries: int = MAX_ENTRIES) -> FolderSize:
    import time
    deadline = time.monotonic() + TIME_BUDGET
    total = files = dirs = seen = 0
    stack = [path]
    truncated = False
    while stack:
        if seen >= max_entries or time.monotonic() > deadline:
            truncated = True
            break
        cur = stack.pop()
        try:
            with os.scandir(cur) as it:
                for e in it:
                    seen += 1
                    try:
                        if e.is_dir(follow_symlinks=False):
                            dirs += 1
                            if e.name.casefold() not in SKIP_DIRS:
                                stack.append(e.path)
                        elif e.is_file(follow_symlinks=False):
                            files += 1
                            total += e.stat(follow_symlinks=False).st_size
                    except OSError:
                        continue
        except OSError:
            continue
    return FolderSize(path, total, files, dirs, truncated)


def _unique(path: str) -> str:
    if not os.path.exists(path):
        return path
    base, ext = os.path.splitext(path)
    for i in range(2, 1000):
        cand = f"{base} ({i}){ext}"
        if not os.path.exists(cand):
            return cand
    return f"{base} ({os.getpid()}){ext}"


def make_zip(path: str) -> str:
    """Zip a file or folder next to itself. Returns the new .zip path."""
    path = os.path.abspath(path)
    if os.path.isdir(path):
        parent, name = os.path.dirname(path.rstrip("\\/")), os.path.basename(path.rstrip("\\/"))
    else:
        parent, name = os.path.dirname(path), os.path.splitext(os.path.basename(path))[0]
    dest = _unique(os.path.join(parent, name + ".zip"))
    with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as z:
        if os.path.isdir(path):
            for root, dirs, files in os.walk(path):
                dirs[:] = [d for d in dirs if d.casefold() not in SKIP_DIRS]
                for f in files:
                    full = os.path.join(root, f)
                    rel = os.path.relpath(full, path)
                    try:
                        z.write(full, rel)
                    except OSError:
                        continue
        else:
            z.write(path, os.path.basename(path))
    return dest


def _safe_member(dest: str, name: str) -> bool:
    target = os.path.abspath(os.path.join(dest, name))
    return target == os.path.abspath(dest) or target.startswith(os.path.abspath(dest) + os.sep)


def extract_zip(path: str) -> str:
    """Extract a .zip next to itself, rejecting zip-slip paths. Returns the destination folder."""
    path = os.path.abspath(path)
    dest = _unique(os.path.splitext(path)[0])
    os.makedirs(dest, exist_ok=True)
    with zipfile.ZipFile(path) as z:
        for info in z.infolist():
            if info.is_dir():
                continue
            if not _safe_member(dest, info.filename):
                continue
            target = os.path.join(dest, info.filename)
            os.makedirs(os.path.dirname(target) or dest, exist_ok=True)
            with z.open(info) as src, open(target, "wb") as out:
                while True:
                    chunk = src.read(1024 * 256)
                    if not chunk:
                        break
                    out.write(chunk)
    return dest


def find_duplicates(path: str, max_entries: int = MAX_ENTRIES) -> list[list[str]]:
    """Groups of identical files (same size + SHA-256 of the first 1 MB). Bounded."""
    by_size: dict[int, list[str]] = {}
    seen = 0
    for root, dirs, files in os.walk(path):
        dirs[:] = [d for d in dirs if d.casefold() not in SKIP_DIRS]
        for f in files:
            seen += 1
            if seen > max_entries:
                break
            full = os.path.join(root, f)
            try:
                size = os.path.getsize(full)
            except OSError:
                continue
            if size > 0:
                by_size.setdefault(size, []).append(full)
        if seen > max_entries:
            break
    groups: list[list[str]] = []
    for files in by_size.values():
        if len(files) < 2:
            continue
        by_hash: dict[str, list[str]] = {}
        for f in files:
            try:
                with open(f, "rb") as fh:
                    digest = hashlib.sha256(fh.read(1024 * 1024)).hexdigest()
            except OSError:
                continue
            by_hash.setdefault(digest, []).append(f)
        groups.extend(g for g in by_hash.values() if len(g) > 1)
    return groups


def open_terminal(path: str) -> None:
    path = os.path.abspath(path)
    if not os.path.isdir(path):
        path = os.path.dirname(path)
    if sys.platform == "win32":
        try:
            subprocess.Popen(["wt.exe", "-d", path], creationflags=NO_WINDOW)
            return
        except Exception:
            pass
        subprocess.Popen(["cmd.exe", "/k", "cd", "/d", path], cwd=path,
                         creationflags=getattr(subprocess, "CREATE_NEW_CONSOLE", 0))
    else:
        subprocess.Popen(["x-terminal-emulator"], cwd=path)


def battery_report() -> str:
    """Generate Windows' battery report to a temp file and return its path."""
    if sys.platform != "win32":
        raise OSError("Battery reports are only available on Windows")
    out = os.path.join(tempfile.gettempdir(), "battery-report.html")
    subprocess.run(["powercfg.exe", "/batteryreport", "/output", out], capture_output=True, timeout=20,
                   creationflags=NO_WINDOW)
    if not os.path.exists(out):
        raise OSError("Windows couldn't create a battery report")
    return out


def _resolve(value: str, known: dict[str, str] | None) -> str | None:
    value = value.strip().strip('"').strip("'")
    if not value:
        return None
    if known and value.casefold() in known:
        return known[value.casefold()]
    if os.path.exists(value):
        return os.path.abspath(value)
    return None


def run_tool(target: str, known: dict[str, str] | None = None) -> tuple[bool, str]:
    """Execute a tool target. Returns (ok, message). Only known prefixes are accepted."""
    prefix, _, value = target.partition(":")
    prefix = prefix.casefold()
    try:
        if prefix == "zip":
            path = _resolve(value, known)
            if not path:
                return False, "That item no longer exists."
            dest = make_zip(path)
            return True, f"Created {os.path.basename(dest)}"
        if prefix == "extract":
            path = _resolve(value, known)
            if not path or not zipfile.is_zipfile(path):
                return False, "That isn't a readable ZIP file."
            dest = extract_zip(path)
            return True, f"Extracted to {os.path.basename(dest)}"
        if prefix == "size":
            path = _resolve(value, known)
            if not path or not os.path.isdir(path):
                return False, "That folder no longer exists."
            return True, folder_size(path).label
        if prefix == "dupes":
            path = _resolve(value, known)
            if not path or not os.path.isdir(path):
                return False, "That folder no longer exists."
            groups = find_duplicates(path)
            n = sum(len(g) - 1 for g in groups)
            return True, f"{len(groups)} duplicate group{'s' if len(groups) != 1 else ''} · {n} extra file{'s' if n != 1 else ''}"
        if prefix == "terminal":
            path = _resolve(value, known)
            if not path:
                return False, "That folder no longer exists."
            open_terminal(path)
            return True, "Opened a terminal"
        if prefix == "battery_report":
            path = battery_report()
            os.startfile(path) if sys.platform == "win32" else None
            return True, "Opened the battery report"
    except Exception as e:
        return False, f"That didn't work: {e}"
    return False, "Unknown tool."


_PATH_QUOTED = re.compile(r'"([^"]+)"|\'([^\']+)\'')
