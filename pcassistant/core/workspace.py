"""Find the projects on this machine: Git repositories and code folders.

The launcher already knows the user's folders (Documents, Desktop, ...); this
module walks a little way into them looking for the markers that make a folder a
project, so `open my project` has something to open.
"""
from __future__ import annotations

import logging
import os
from dataclasses import dataclass

log = logging.getLogger(__name__)

# A folder holding one of these is a project.
MARKERS = (
    ".git", "package.json", "pyproject.toml", "Cargo.toml", "go.mod",
    "pom.xml", "build.gradle", "composer.json", "Gemfile", "CMakeLists.txt",
    "*.sln", "*.csproj", "requirements.txt", "pubspec.yaml",
)
MAX_DEPTH = 3
MAX_PROJECTS = 200

# The editors a project can be opened in.  The first one found on the machine wins.
EDITORS = {
    "vscode": ("Visual Studio Code", ("code.cmd", "code.exe", "code"),
               r"%LOCALAPPDATA%\Programs\Microsoft VS Code\bin\code.cmd",
               r"%ProgramFiles%\Microsoft VS Code\bin\code.cmd"),
    "cursor": ("Cursor", ("cursor.cmd", "cursor.exe", "cursor"),
               r"%LOCALAPPDATA%\Programs\cursor\bin\cursor.cmd",
               r"%ProgramFiles%\cursor\bin\cursor.cmd"),
    "terminal": ("Windows Terminal", ("wt.exe",), r"%LOCALAPPDATA%\Microsoft\WindowsApps\wt.exe", ""),
    "idea": ("IntelliJ IDEA", ("idea64.exe",),
             r"%ProgramFiles%\JetBrains\IntelliJ IDEA Community\bin\idea64.exe", ""),
}


@dataclass(frozen=True)
class Workspace:
    """A project folder."""

    path: str
    name: str
    kind: str = "project"          # "git" | "project"
    branch: str = ""

    @property
    def key(self) -> str:
        return f"workspace:{self.path.casefold()}"


def find_editors() -> dict[str, str]:
    """The editors that are actually installed, as {id: executable path}."""
    found: dict[str, str] = {}
    for key, (_label, names, *paths) in EDITORS.items():
        for name in names:
            path = shutil_which(name)
            if path:
                found[key] = path
                break
        else:
            for raw in paths:
                if not raw:
                    continue
                expanded = os.path.expandvars(raw)
                if os.path.exists(expanded):
                    found[key] = expanded
                    break
    return found


def shutil_which(name: str) -> str:
    from shutil import which
    try:
        return which(name) or ""
    except Exception:
        return ""


def _git_branch(path: str) -> str:
    """The checked-out branch, read from .git/HEAD (no git binary needed)."""
    head = os.path.join(path, ".git", "HEAD")
    try:
        with open(head, encoding="utf-8", errors="replace") as fh:
            line = fh.readline().strip()
    except OSError:
        return ""
    if line.startswith("ref:"):
        return line.partition("ref:")[2].strip().rsplit("/", 1)[-1]
    return line[:7]


def _is_project(path: str, files: list[str]) -> bool:
    """Does this folder look like a project?"""
    if os.path.isdir(os.path.join(path, ".git")):
        return True
    low = {f.casefold() for f in files}
    for marker in MARKERS:
        if "*" in marker:
            if any(f.casefold().endswith(marker[1:].casefold()) for f in files):
                return True
        elif marker.casefold() in low:
            return True
    return False


def scan(roots: list[str], *, max_depth: int = MAX_DEPTH, limit: int = MAX_PROJECTS) -> list[Workspace]:
    """Find the projects under the given roots."""
    out: list[Workspace] = []
    seen: set[str] = set()
    for root in roots:
        if not root or not os.path.isdir(root):
            continue
        base = os.path.abspath(root)
        base_depth = base.rstrip("\\/").count(os.sep)
        for dirpath, dirs, files in os.walk(base, topdown=True, onerror=lambda _e: None):
            depth = dirpath.rstrip("\\/").count(os.sep) - base_depth
            if depth >= max_depth:
                dirs[:] = []
            dirs[:] = [d for d in dirs if not d.startswith(".") or d == ".git"]
            if dirpath != base and _is_project(dirpath, files):
                key = os.path.normcase(dirpath)
                if key not in seen:
                    seen.add(key)
                    name = os.path.basename(dirpath.rstrip("\\/")) or dirpath
                    out.append(Workspace(dirpath, name, "git" if ".git" in dirs else "project",
                                         _git_branch(dirpath)))
                    if len(out) >= limit:
                        return out
                # A project inside a project is rarely interesting: stop here.
                dirs[:] = []
    return out


def open_workspace(path: str, app: str = "vscode") -> bool:
    """Open a project folder in an editor."""
    if not os.path.isdir(path):
        return False
    editors = find_editors()
    exe = editors.get(app) or editors.get("vscode")
    if not exe:
        # Fall back to whatever Windows thinks opens a folder.
        if hasattr(os, "startfile"):
            os.startfile(path)  # type: ignore[attr-defined]
            return True
        return False
    import subprocess
    try:
        if app == "terminal":
            subprocess.Popen([exe, "-d", path], creationflags=getattr(subprocess, "CREATE_NEW_CONSOLE", 0))
        else:
            subprocess.Popen([exe, path])
        return True
    except OSError:
        log.exception("couldn't open %s in %s", path, app)
        return False
