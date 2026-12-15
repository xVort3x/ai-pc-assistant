"""File operations behind the action menu: rename, duplicate, move, checksum, new item,
and delete-to-trash with undo.

Everything here is a plain function over paths, so it is testable without Qt. Destructive
moves go to a per-user trash folder first (a delete you cannot undo is not an action, it is
an accident), and `prune_trash` keeps that folder from growing forever.
"""
from __future__ import annotations

import hashlib
import os
import shutil
import time
from dataclasses import dataclass
from pathlib import Path

CHUNK = 1024 * 256
TRASH_MAX_AGE = 7 * 24 * 3600          # a week: after that the trash is pruned


def file_uri(path: str) -> str:
    """`file:///C:/...` for a path (the form a browser or a shell understands)."""
    return Path(os.path.abspath(path)).as_uri()


def checksum(path: str, algo: str = "sha256") -> str:
    """The digest of a file, read in chunks so a huge file never lands in memory."""
    h = hashlib.new(algo)
    with open(path, "rb") as fh:
        while chunk := fh.read(CHUNK):
            h.update(chunk)
    return h.hexdigest()


def _unique(path: str) -> str:
    if not os.path.exists(path):
        return path
    base, ext = os.path.splitext(path)
    for i in range(2, 1000):
        cand = f"{base} ({i}){ext}"
        if not os.path.exists(cand):
            return cand
    return f"{base} ({os.getpid()}){ext}"


def rename(path: str, new_name: str) -> str:
    """Rename in place. Returns the new path. A name that already exists is refused."""
    new_name = (new_name or "").strip().strip('"')
    if not new_name:
        raise ValueError("A new name is needed")
    parent = os.path.dirname(os.path.abspath(path))
    dest = os.path.join(parent, new_name)
    if os.path.normcase(dest) == os.path.normcase(os.path.abspath(path)):
        return dest
    if os.path.exists(dest):
        raise FileExistsError(f"{new_name} already exists here")
    os.rename(path, dest)
    return dest


def duplicate(path: str) -> str:
    """Copy a file or folder next to itself as `name - copy.ext`. Returns the copy's path."""
    path = os.path.abspath(path.rstrip("\\/"))
    parent, name = os.path.split(path)
    base, ext = os.path.splitext(name)
    dest = _unique(os.path.join(parent, f"{base} - copy{ext}"))
    if os.path.isdir(path):
        shutil.copytree(path, dest)
    else:
        shutil.copy2(path, dest)
    return dest


def move(path: str, dest_dir: str) -> str:
    """Move into `dest_dir`, keeping the name (a clash gets ` (2)`)."""
    if not os.path.isdir(dest_dir):
        raise NotADirectoryError(dest_dir)
    dest = _unique(os.path.join(dest_dir, os.path.basename(path.rstrip("\\/"))))
    shutil.move(path, dest)
    return dest


def new_folder(parent: str, name: str = "New folder") -> str:
    path = _unique(os.path.join(parent, (name or "New folder").strip()))
    os.makedirs(path, exist_ok=True)
    return path


def new_file(parent: str, name: str = "New file.txt") -> str:
    path = _unique(os.path.join(parent, (name or "New file.txt").strip()))
    with open(path, "x", encoding="utf-8"):
        pass
    return path


@dataclass(frozen=True)
class TrashEntry:
    """Where a deleted item went, so it can come back."""
    original: str
    stored: str
    at: float = 0.0

    def to_dict(self) -> dict:
        return {"original": self.original, "stored": self.stored, "at": self.at}

    @classmethod
    def from_dict(cls, d: dict) -> "TrashEntry":
        return cls(str(d.get("original", "")), str(d.get("stored", "")), float(d.get("at", 0.0)))


def trash(path: str, trash_root: str) -> TrashEntry:
    """Move an item into the app's trash folder. `restore` puts it back."""
    path = os.path.abspath(path.rstrip("\\/"))
    if not os.path.exists(path):
        raise FileNotFoundError(path)
    stamp = time.strftime("%Y%m%d-%H%M%S") + f"-{int(time.time() * 1000) % 1000:03d}"
    dest_dir = os.path.join(trash_root, stamp)
    os.makedirs(dest_dir, exist_ok=True)
    stored = os.path.join(dest_dir, os.path.basename(path))
    shutil.move(path, stored)
    return TrashEntry(path, stored, time.time())


def restore(entry: TrashEntry) -> str:
    """Put a trashed item back where it came from. Returns the path it landed on."""
    if not os.path.exists(entry.stored):
        raise FileNotFoundError(entry.stored)
    parent = os.path.dirname(entry.original) or "."
    os.makedirs(parent, exist_ok=True)
    dest = _unique(entry.original)
    shutil.move(entry.stored, dest)
    folder = os.path.dirname(entry.stored)
    try:
        os.rmdir(folder)                    # only succeeds when the entry folder is empty
    except OSError:
        pass
    return dest


def prune_trash(trash_root: str, max_age: float = TRASH_MAX_AGE) -> int:
    """Delete trash entries older than `max_age`. Returns how many were removed."""
    if not os.path.isdir(trash_root):
        return 0
    cutoff = time.time() - max_age
    removed = 0
    for name in os.listdir(trash_root):
        full = os.path.join(trash_root, name)
        try:
            if os.path.getmtime(full) < cutoff:
                shutil.rmtree(full) if os.path.isdir(full) else os.remove(full)
                removed += 1
        except OSError:
            continue
    return removed
