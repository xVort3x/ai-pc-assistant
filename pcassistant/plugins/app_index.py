"""Installed-application index: Start Menu shortcuts + Store (MSIX) apps."""
from __future__ import annotations

import json
import logging
import os
import subprocess
import sys
import tempfile
import threading
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Callable

from pcassistant.core.app_classify import (
    ModelLabeler,
    annotate,
    apply_model_labels,
    classify as classify_app,
    read,
)

log = logging.getLogger(__name__)

_SKIP_WORDS = ("uninstall", "readme", "release notes", "license", "documentation", "website")

# App Paths registers helper binaries next to the real app: Office internals, legacy IE,
# Electron sub-processes. They are launchable but never what someone searches for.
_APP_PATH_JUNK = frozenset({
    "iediagcmd", "iexplore", "skypeserver", "msoadfsb", "msoasb", "msoxmled",
    "sdxhelper", "licensemanagershellext", "tabtip", "wab", "wabmig",
    "windowsuploadmanager", "windowsinstaller", "shellmcpservers.packaging",
    "windowspackagemanagerserver", "windowsupdatemanager", "windowsupdatemanagerserver",
})
_APP_PATH_JUNK_PARTS = ("uninstall", "helper", "shellext", "diag", "-askpass", "-proxy")

_UWP_SCRIPT = r"""
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$pk=@{}; Get-AppxPackage | ForEach-Object { $pk[$_.PackageFamilyName]=$_ }
Get-StartApps | Where-Object { $_.AppID } | ForEach-Object {
  $p=$pk[($_.AppID -split '!')[0]]
  [pscustomobject]@{Name=$_.Name;AppID=$_.AppID;Version="$($p.Version)";Arch="$($p.Architecture)";Path="$($p.InstallLocation)"}
} | ConvertTo-Json -Compress
"""


@dataclass
class AppEntry:
    name: str
    target: str
    badge: str = "Application"
    details: dict = field(default_factory=dict)


def _resolve_shortcuts_powershell(paths: list[str]) -> dict[str, dict]:
    """Resolve many .lnk files in one PowerShell/COM call.

    For every shortcut we read both the target (the .exe, so the icon never carries Windows'
    shortcut-arrow overlay) and the icon location (which is often the only thing left when the
    target is gone: ``%windir%\\system32\\imageres.dll,-27`` for Control Panel, for example).

    This is the dependency-free fallback for machines without ``comtypes``.
    """
    if not paths or sys.platform != "win32":
        return {}
    script = (
        "[Console]::OutputEncoding = [System.Text.Encoding]::UTF8\n"
        "$sh = New-Object -ComObject WScript.Shell\n"
        "$out = @{}\n"
        "Get-Content -LiteralPath $env:PCASSIST_SHORTCUTS -Encoding UTF8 | ForEach-Object {\n"
        "  $p = $_.Trim()\n"
        "  if ($p) { try {\n"
        "    $l = $sh.CreateShortcut($p)\n"
        "    $t = $l.TargetPath; $i = $l.IconLocation\n"
        "    if ($t -or $i) { $out[$p] = @{ t = $t; i = $i } }\n"
        "  } catch {} }\n"
        "}\n"
        "$out | ConvertTo-Json -Compress -Depth 3\n"
    )
    tmp = None
    try:
        fd, tmp = tempfile.mkstemp(suffix=".txt", prefix="pcassistant-links-")
        with os.fdopen(fd, "w", encoding="utf-8-sig") as fh:
            fh.write("\n".join(paths))
        env = dict(os.environ, PCASSIST_SHORTCUTS=tmp)
        cp = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script],
            capture_output=True, text=True, encoding="utf-8", timeout=90, env=env,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        raw = (cp.stdout or "").strip()
        if not raw:
            return {}
        data = json.loads(raw)
    except Exception:
        log.debug("batch shortcut resolution failed", exc_info=True)
        return {}
    finally:
        if tmp:
            try:
                os.unlink(tmp)
            except OSError:
                pass
    if not isinstance(data, dict):
        return {}
    out: dict[str, dict] = {}
    for key, value in data.items():
        if isinstance(value, dict):
            out[str(key)] = {"target": str(value.get("t") or ""), "icon": str(value.get("i") or "")}
    return out


def _shortcut_resolver():
    """Return a callable resolving a .lnk to its target .exe and its icon location.

    Windows draws a shortcut-arrow overlay when an icon is requested for a .lnk. Using the
    resolved target instead gives us the same crisp, unbadged icon that the Start Menu shows.
    The icon location is the fallback for links whose target is gone (shell links such as
    Control Panel and Run, or an app that was uninstalled).

    ``comtypes`` is used when installed; otherwise the scan batch-resolves through PowerShell
    (WScript.Shell), so the fix works without adding a dependency.
    """
    if sys.platform != "win32":
        return lambda _path: ""
    shell = None
    try:
        import comtypes.client
        shell = comtypes.client.CreateObject("WScript.Shell", dynamic=True)
    except Exception:
        log.debug("comtypes unavailable; shortcut targets will be resolved through PowerShell")

    cache: dict[str, dict] = {}

    def _clean(raw: str) -> str:
        target = os.path.expandvars((raw or "").strip())
        return target if target and os.path.exists(target) else ""

    def resolve(path: str) -> dict:
        if path in cache:
            return cache[path]
        info = {"target": "", "icon": ""}
        if shell is not None:
            try:
                link = shell.CreateShortcut(path)
                info = {"target": _clean(link.TargetPath), "icon": (link.IconLocation or "").strip()}
            except Exception:
                info = {"target": "", "icon": ""}
        cache[path] = info
        return info

    def resolve_many(paths: list[str]) -> dict[str, dict]:
        todo = [p for p in paths if p not in cache]
        if todo and shell is None:
            for path, info in _resolve_shortcuts_powershell(todo).items():
                cache[path] = {"target": _clean(info.get("target", "")), "icon": info.get("icon", "")}
            for path in todo:
                cache.setdefault(path, {"target": "", "icon": ""})
        else:
            for path in todo:
                resolve(path)
        return {path: cache.get(path, {"target": "", "icon": ""}) for path in paths}

    resolve.resolve_many = resolve_many          # type: ignore[attr-defined]
    return resolve


def scan_start_menu() -> list[AppEntry]:
    roots = [os.path.join(os.environ.get(v, ""), "Microsoft", "Windows", "Start Menu", "Programs")
             for v in ("PROGRAMDATA", "APPDATA")]
    resolve = _shortcut_resolver()
    found: list[tuple[str, str]] = []
    for root in roots:
        if not os.path.isdir(root):
            continue
        for dirpath, _dirs, files in os.walk(root):
            for f in files:
                stem, ext = os.path.splitext(f)
                if ext.lower() != ".lnk" or any(w in stem.lower() for w in _SKIP_WORDS):
                    continue
                found.append((stem, os.path.join(dirpath, f)))

    batch = getattr(resolve, "resolve_many", None)
    try:
        infos = batch([path for _stem, path in found]) if batch else {p: resolve(p) for _stem, p in found}
    except Exception:
        log.exception("shortcut target resolution failed")
        infos = {}
    out: list[AppEntry] = []
    for stem, path in found:
        info = infos.get(path) or {}
        target = info.get("target") or ""
        icon = info.get("icon") or ""
        details = {"Path": path, "TargetChecked": True, "IconChecked": True,
                   "Surface": "start_menu"}
        if target:
            details["Target"] = target
        if icon:
            details["Icon"] = icon
        out.append(AppEntry(stem, path, "Application", details))
    return out


def scan_uwp() -> list[AppEntry]:
    try:
        cp = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", _UWP_SCRIPT],
                            capture_output=True, text=True, encoding="utf-8", timeout=45,
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        data = json.loads(cp.stdout) if cp.stdout.strip() else []
    except Exception:
        log.exception("Store app scan failed")
        return []
    if isinstance(data, dict):
        data = [data]
    out = []
    for d in data:
        det = {"Version": d.get("Version", ""), "Architecture": _arch(d.get("Arch", "")),
               "Path": d.get("Path", ""), "ID": d["AppID"], "Surface": "uwp"}
        out.append(AppEntry(d["Name"], f"shell:AppsFolder\\{d['AppID']}", "Store app",
                            {k: v for k, v in det.items() if v}))
    return out


def _arch(code: str) -> str:
    return {"0": "x86", "5": "ARM", "9": "x64", "12": "ARM64", "11": "Neutral"}.get(str(code), str(code))


def _read_app_paths() -> list[tuple[str, str]]:
    """(exe file name, full path) from HKLM + HKCU ``App Paths``.

    This is the surface Win+R resolves against, so it catches apps that ship no Start Menu
    shortcut at all (``pwsh``, ``winget``). Raycast indexes every launchable app the OS knows
    about; on Windows the App Paths key is the part of that surface the Start Menu misses.
    """
    if sys.platform != "win32":
        return []
    try:
        import winreg
    except ImportError:
        return []
    key = r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths"
    rows: list[tuple[str, str]] = []
    for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
        try:
            root = winreg.OpenKey(hive, key)
        except OSError:
            continue
        with root:
            index = 0
            while True:
                try:
                    sub = winreg.EnumKey(root, index)
                except OSError:
                    break
                index += 1
                try:
                    with winreg.OpenKey(root, sub) as entry:
                        raw = winreg.QueryValue(entry, None) or ""
                except OSError:
                    continue
                path = os.path.expandvars(str(raw).strip().strip('"'))
                if path:
                    rows.append((sub, path))
    return rows


def _app_path_entries(rows: list[tuple[str, str]]) -> list[AppEntry]:
    """Turn raw App Paths rows into app entries, dropping helpers and missing files."""
    out: list[AppEntry] = []
    for exe_name, path in rows:
        if not path or not os.path.isfile(path):
            continue
        stem = os.path.splitext(exe_name or os.path.basename(path))[0]
        low = stem.casefold()
        if low in _APP_PATH_JUNK or any(part in low for part in _APP_PATH_JUNK_PARTS):
            continue
        if os.sep + "resources" + os.sep in path.casefold():
            continue                       # Electron sub-process living beside the real binary
        out.append(AppEntry(stem, path, "Application",
                            {"Path": path, "Target": path, "Source": "App Paths",
                             "Surface": "app_paths"}))
    return out


def scan_app_paths() -> list[AppEntry]:
    return _app_path_entries(_read_app_paths())


def _surface_signature() -> list:
    """A cheap fingerprint of the Start Menu tree: (shortcut count, newest mtime).

    Raycast tails the NTFS USN journal to know the app surface moved (``change-journal.json``).
    That needs a volume handle and per-volume bookkeeping; at app scale a stat walk over the
    few hundred shortcuts is a millisecond and catches the same event — a new install or an
    uninstall — which is what makes a warm cache go stale.
    """
    count = 0
    newest = 0
    for var in ("PROGRAMDATA", "APPDATA"):
        root = os.path.join(os.environ.get(var, ""), "Microsoft", "Windows", "Start Menu", "Programs")
        if not os.path.isdir(root):
            continue
        for dirpath, _dirs, files in os.walk(root):
            for name in files:
                if not name.lower().endswith(".lnk"):
                    continue
                count += 1
                try:
                    mtime = int(os.stat(os.path.join(dirpath, name)).st_mtime)
                except OSError:
                    continue
                if mtime > newest:
                    newest = mtime
    return [count, newest]


def default_scanners() -> list[Callable[[], list[AppEntry]]]:
    # Order matters: refresh() keeps the first entry per name, so the richer Start Menu and
    # Store names ("Visual Studio Code") win over a bare App Paths stem ("code").
    return [scan_uwp, scan_start_menu, scan_app_paths] if sys.platform == "win32" else []


class AppIndex:
    def __init__(self, cache_path: Path | None = None,
                 scanners: list[Callable[[], list[AppEntry]]] | None = None,
                 classifier: Callable[..., object] = classify_app,
                 model_labeler: ModelLabeler | None = None):
        self._cache = cache_path
        self._scanners = default_scanners() if scanners is None else scanners
        self._classifier = classifier
        self._model_labeler = model_labeler
        self._lock = threading.Lock()
        self._entries: list[AppEntry] = []
        self._signature: list | None = None
        self._lookup: tuple | None = None
        if cache_path and cache_path.exists():
            try:
                data = json.loads(cache_path.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    self._entries = [AppEntry(**e) for e in data.get("entries", [])]
                    self._signature = data.get("signature")
                else:
                    # A bare entry list predates change detection: no signature means the
                    # next launch rescans once, then the cache carries one.
                    self._entries = [AppEntry(**e) for e in data]
            except Exception:
                log.exception("app cache unreadable")
        self._ensure_classified(self._entries)

    @staticmethod
    def _surface_of(entry: AppEntry) -> str:
        det = entry.details or {}
        surface = str(det.get("Surface", "") or "")
        if surface:
            return surface
        if det.get("ID"):
            return "uwp"
        if det.get("Source") == "App Paths":
            return "app_paths"
        if str(det.get("Path", "")).lower().endswith(".lnk") or det.get("TargetChecked"):
            return "start_menu"
        return ""

    def _ensure_classified(self, entries: list[AppEntry]) -> None:
        """Backfill deterministic classification for entries that lack provenance."""
        for e in entries:
            if read(e.details) is not None:
                continue
            surface = self._surface_of(e)
            target = str(e.details.get("Target") or e.target or "")
            c = self._classifier(e.name, target, e.details, surface=surface)
            annotate(e.details, c)

    def entries(self) -> list[AppEntry]:
        with self._lock:
            return list(self._entries)

    def lookup(self) -> tuple[dict[str, str], dict[str, dict]]:
        """(resolved shortcut target, current details) keyed by the app's target path.

        The launcher needs these on every keystroke to repair rows that were saved
        before shortcut targets were resolved.  They are built once per scan instead
        of once per search, and rebuilt whenever the entry list changes.
        """
        with self._lock:
            entries = self._entries
            cached = self._lookup
            if cached is None or cached[0] is not entries or cached[1] != len(entries):
                targets: dict[str, str] = {}
                fresh: dict[str, dict] = {}
                for e in entries:
                    key = e.target.casefold()
                    fresh[key] = e.details
                    if e.details.get("Target"):
                        targets[key] = e.details["Target"]
                self._lookup = (entries, len(entries), targets, fresh)
                cached = self._lookup
            return cached[2], cached[3]

    def needs_scan(self) -> bool:
        return bool(self._scanners) and not self._entries

    def needs_refresh(self) -> bool:
        """True for an empty cache, one that predates shortcut-target resolution, or one
        whose app surface moved since it was written.

        The surface check is the change journal: without it a warm cache never learns about
        an app installed after the last scan, which is why new installs were invisible.
        Shortcuts whose target genuinely cannot be resolved (Control Panel, Run, shell links)
        carry ``TargetChecked`` so they don't force a rescan on every launch. ``IconChecked``
        does the same for the icon location, which is what those shell links really need.
        """
        if self.needs_scan():
            return True
        if self._scanners and _surface_signature() != self._signature:
            return True
        for e in self.entries():
            if not e.target.lower().endswith(".lnk"):
                continue
            if not e.details.get("Target") and not e.details.get("TargetChecked"):
                return True
            if not e.details.get("IconChecked"):
                return True
        return False

    def refresh(self) -> int:
        merged: dict[str, AppEntry] = {}
        claimed: set[str] = set()          # exe basenames already indexed under a real name
        for scan in self._scanners:
            try:
                entries = scan()
            except Exception:
                log.exception("scanner %s failed", getattr(scan, "__name__", scan))
                continue
            for e in entries:
                key = e.name.casefold()
                if key in merged:
                    continue
                target = (e.details.get("Target") or e.target or "").strip()
                exe = os.path.basename(target).casefold() if target else ""
                # App Paths registers a bare exe stem ("code") for a binary the Start Menu
                # already indexes under its real name ("Visual Studio Code"). One entry per
                # launchable binary, the way Raycast does it. Only App Paths is collapsed:
                # Start Menu shortcuts to one exe are distinct launches and must both stay.
                if exe and exe in claimed and e.details.get("Source") == "App Paths":
                    continue
                merged[key] = e
                if exe:
                    claimed.add(exe)
        entries = sorted(merged.values(), key=lambda e: e.name.casefold())
        self._ensure_classified(entries)
        signature = _surface_signature() if self._scanners else None
        with self._lock:
            self._entries = entries
            self._signature = signature
            self._lookup = None                   # the cached lookups are stale now
        self._write_cache(entries, signature)
        return len(entries)

    def _write_cache(self, entries: list[AppEntry], signature: list | None) -> None:
        if not self._cache:
            return
        try:
            self._cache.write_text(
                json.dumps({"signature": signature, "entries": [asdict(e) for e in entries]}),
                encoding="utf-8")
        except OSError:
            log.exception("couldn't write app cache")

    def refresh_async(self, done: Callable[[int], None] | None = None) -> None:
        def run():
            n = self.refresh()
            labeler = self._model_labeler
            if labeler is not None:
                with self._lock:
                    snapshot = list(self._entries)
                    signature = self._signature
                if apply_model_labels(snapshot, labeler):
                    with self._lock:
                        fresh = list(self._entries)
                        signature = self._signature
                    self._write_cache(fresh, signature)
            if done:
                done(n)
        threading.Thread(target=run, daemon=True, name="app-index").start()
