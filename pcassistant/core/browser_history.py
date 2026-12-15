"""Search the browser history and the bookmarks.

Chrome, Edge and the other Chromium browsers keep their history in a SQLite file
that is usually locked while the browser runs, so it is copied to a temporary
file first and read from there.  Firefox keeps the same data in ``places.sqlite``.
"""
from __future__ import annotations

import json
import logging
import os
import shutil
import sqlite3
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

log = logging.getLogger(__name__)

MAX_ROWS = 400
HISTORY_DAYS = 90


@dataclass(frozen=True)
class BrowserEntry:
    """One visited page or bookmark."""

    title: str
    url: str
    at: float = 0.0
    source: str = ""            # "Chrome", "Edge", "Firefox"
    bookmarked: bool = False

    @property
    def key(self) -> str:
        return f"browser:{self.source}:{self.url}"


def _local() -> Path:
    base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
    return base


def chromium_profiles() -> list[tuple[str, Path]]:
    """(browser name, profile folder) for every Chromium browser on this machine."""
    out: list[tuple[str, Path]] = []
    local = _local()
    for name, folder in (("Chrome", "Google/Chrome/User Data"),
                          ("Edge", "Microsoft/Edge/User Data"),
                          ("Brave", "BraveSoftware/Brave-Browser/User Data"),
                          ("Vivaldi", "Vivaldi/User Data")):
        root = local / folder
        if not root.is_dir():
            continue
        for profile in sorted(root.iterdir()):
            if not profile.is_dir():
                continue
            if profile.name == "Default" or profile.name.startswith("Profile "):
                out.append((name, profile))
    return out


def firefox_profiles() -> list[tuple[str, Path]]:
    """(browser name, profile folder) for every Firefox profile."""
    out: list[tuple[str, Path]] = []
    base = Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming")
    root = base / "Mozilla" / "Firefox" / "Profiles"
    if not root.is_dir():
        return out
    for profile in sorted(root.iterdir()):
        if profile.is_dir() and (profile / "places.sqlite").exists():
            out.append(("Firefox", profile))
    return out


def _copy_db(source: Path) -> Path | None:
    """Copy a SQLite file so it can be read while the browser holds it open."""
    if not source.exists():
        return None
    try:
        handle, tmp = tempfile.mkstemp(prefix="pcassist-db-", suffix=".sqlite")
        os.close(handle)
        shutil.copy2(source, tmp)
        return Path(tmp)
    except OSError:
        log.debug("couldn't copy %s", source, exc_info=True)
        return None


def _rows(query: str, sql: str, params: tuple) -> list[tuple]:
    con = None
    try:
        con = sqlite3.connect(f"file:{query}?mode=ro", uri=True, timeout=2)
        con.row_factory = None
        return con.execute(sql, params).fetchall()
    except sqlite3.Error:
        log.debug("history query failed", exc_info=True)
        return []
    finally:
        if con is not None:
            try:
                con.close()
            except sqlite3.Error:
                pass


def _chromium_history(profile: Path, browser: str) -> list[BrowserEntry]:
    source = profile / "History"
    tmp = _copy_db(source)
    if tmp is None:
        return []
    try:
        cutoff = int((time.time() - HISTORY_DAYS * 86400) * 1_000_000)   # Chrome uses microseconds
        rows = _rows(str(tmp), "SELECT url, title, last_visit_time FROM urls "
                               "WHERE last_visit_time > ? ORDER BY last_visit_time DESC LIMIT ?",
                     (cutoff, MAX_ROWS))
    finally:
        tmp.unlink(missing_ok=True)
    out: list[BrowserEntry] = []
    for url, title, stamp in rows:
        if not url or url.startswith(("chrome://", "edge://", "about:", "devtools://")):
            continue
        out.append(BrowserEntry(str(title or url), str(url), float(stamp or 0) / 1_000_000, browser))
    return out


def _chromium_bookmarks(profile: Path, browser: str) -> list[BrowserEntry]:
    """The Chromium Bookmarks file is plain JSON."""
    source = profile / "Bookmarks"
    try:
        raw = json.loads(source.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    out: list[BrowserEntry] = []

    def walk(node):
        if not isinstance(node, dict):
            return
        if node.get("type") == "url" and node.get("url"):
            out.append(BrowserEntry(str(node.get("name") or node["url"]), str(node["url"]),
                                    0.0, browser, True))
        for child in node.get("children", []) or []:
            walk(child)

    roots = raw.get("roots", {}) if isinstance(raw, dict) else {}
    for key in ("bookmark_bar", "other", "synced"):
        walk(roots.get(key, {}))
    return out


def _firefox_history(profile: Path, browser: str) -> list[BrowserEntry]:
    tmp = _copy_db(profile / "places.sqlite")
    if tmp is None:
        return []
    try:
        rows = _rows(str(tmp), "SELECT url, title, last_visit_date FROM moz_places "
                               "WHERE last_visit_date IS NOT NULL ORDER BY last_visit_date DESC LIMIT ?",
                     (MAX_ROWS,))
    finally:
        tmp.unlink(missing_ok=True)
    out: list[BrowserEntry] = []
    for url, title, stamp in rows:
        if not url or url.startswith(("about:", "moz-extension:")):
            continue
        # Firefox stores microseconds as well, but with a different epoch.
        out.append(BrowserEntry(str(title or url), str(url), float(stamp or 0) / 1_000_000, browser))
    return out


def _firefox_bookmarks(profile: Path, browser: str) -> list[BrowserEntry]:
    tmp = _copy_db(profile / "places.sqlite")
    if tmp is None:
        return []
    try:
        rows = _rows(str(tmp), "SELECT b.title, p.url FROM moz_bookmarks b "
                               "JOIN moz_places p ON p.id = b.fk WHERE p.url IS NOT NULL", ())
    finally:
        tmp.unlink(missing_ok=True)
    return [BrowserEntry(str(title or url), str(url), 0.0, browser, True) for title, url in rows]


def history(limit: int = 200) -> list[BrowserEntry]:
    """The visited pages of every browser, newest first."""
    out: list[BrowserEntry] = []
    for browser, profile in chromium_profiles():
        out.extend(_chromium_history(profile, browser))
    for browser, profile in firefox_profiles():
        out.extend(_firefox_history(profile, browser))
    out.sort(key=lambda e: -e.at)
    return out[:limit]


def bookmarks(limit: int = 200) -> list[BrowserEntry]:
    """The bookmarked pages of every browser."""
    out: list[BrowserEntry] = []
    for browser, profile in chromium_profiles():
        out.extend(_chromium_bookmarks(profile, browser))
    for browser, profile in firefox_profiles():
        out.extend(_firefox_bookmarks(profile, browser))
    return out[:limit]


def search(query: str, limit: int = 30, include_bookmarks: bool = True) -> list[BrowserEntry]:
    """The pages whose title or address matches the query."""
    q = (query or "").strip().casefold()
    if not q:
        return []
    entries = history(400)
    if include_bookmarks:
        entries += bookmarks(400)
    terms = q.split()
    out: list[BrowserEntry] = []
    seen: set[str] = set()
    for e in entries:
        hay = f"{e.title} {e.url}".casefold()
        if not all(t in hay for t in terms):
            continue
        if e.url in seen:
            continue
        seen.add(e.url)
        out.append(e)
        if len(out) >= limit:
            break
    return out
