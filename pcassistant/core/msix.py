"""Real Store (MSIX) app icons: read AppxManifest.xml and pick the best logo file."""
from __future__ import annotations

import glob
import os
import re
import sys
import xml.etree.ElementTree as ET
from dataclasses import dataclass

# Preference order for the ~48 px list icon; unplated variants are transparent (look best on the dark panel)
_PREFS = ["targetsize-48_altform-unplated", "targetsize-64_altform-unplated", "targetsize-48", "targetsize-64",
          "targetsize-44_altform-unplated", "targetsize-44", "targetsize-32_altform-unplated", "targetsize-32",
          "targetsize-256_altform-unplated", "targetsize-256", "scale-200", "scale-150", "scale-125", "scale-100",
          "scale-400", ""]
_LOGO_ATTRS = ("Square44x44Logo", "Square30x30Logo", "Square71x71Logo", "Square150x150Logo", "Logo")


@dataclass(frozen=True)
class StoreLogo:
    path: str
    background: str | None = None      # e.g. "#0078D4"; None when transparent


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def external_location(install_dir: str) -> str:
    """Where a sparse package really lives.

    Store packages that only carry an identity ("sparse" or "split" packages) keep their files
    somewhere else entirely — the registry records that place as ``PackageRootFolder``.
    """
    if sys.platform != "win32" or not install_dir:
        return ""
    package = os.path.basename(os.path.normpath(install_dir))
    if not package:
        return ""
    try:
        import winreg
        key = (r"Software\Classes\Local Settings\Software\Microsoft\Windows"
               r"\CurrentVersion\AppModel\Repository\Packages" + "\\" + package)
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as handle:
            root, _ = winreg.QueryValueEx(handle, "PackageRootFolder")
            return str(root)
    except OSError:
        return ""


def current_install_dir(install_dir: str) -> str:
    """The folder of the version that is installed *now*.

    A Store update moves the package to a new folder (``Claude_4.0.0`` becomes
    ``Claude_4.1.0``) and deletes the old one, which leaves saved shortcuts and history
    pointing at a folder that no longer exists.
    """
    if sys.platform != "win32" or not install_dir:
        return ""
    package = os.path.basename(os.path.normpath(install_dir))
    name = package.split("_")[0]
    if not name:
        return ""
    apps_root = os.path.join(os.environ.get("ProgramFiles", r"C:\Program Files"), "WindowsApps")
    try:
        import winreg
        key = (r"Software\Classes\Local Settings\Software\Microsoft\Windows"
               r"\CurrentVersion\AppModel\Repository\Packages")
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as handle:
            index = 0
            while True:
                try:
                    full = winreg.EnumKey(handle, index)
                except OSError:
                    break
                index += 1
                if not full.startswith(name + "_"):
                    continue
                folder = os.path.join(apps_root, full)
                if os.path.isdir(folder):
                    return folder
    except OSError:
        return ""
    return ""


def _pick(base_path: str) -> str | None:
    stem, ext = os.path.splitext(base_path)
    ext = ext or ".png"
    for pref in _PREFS:
        if pref == "":
            if os.path.isfile(stem + ext):
                return stem + ext
            continue
        for cand in (f"{stem}.{pref}{ext}", f"{stem}.contrast-standard_{pref}{ext}"):
            if os.path.isfile(cand):
                return cand
    hits = sorted(glob.glob(glob.escape(stem) + ".*" + ext))     # any scale/size variant at all
    return hits[0] if hits else None


def find_logo(install_dir: str, app_id: str = "") -> StoreLogo | None:
    """app_id may be the full AUMID ("Family!App") or just the Application Id."""
    manifest = os.path.join(install_dir, "AppxManifest.xml")
    if not os.path.isfile(manifest):
        # The package was updated: the folder we saved points at the version that was removed.
        moved = current_install_dir(install_dir)
        if moved and os.path.normcase(moved) != os.path.normcase(install_dir):
            install_dir = moved
            manifest = os.path.join(install_dir, "AppxManifest.xml")
            if not os.path.isfile(manifest):
                return None
    try:
        root = ET.parse(manifest).getroot()
    except (ET.ParseError, OSError):
        return None
    want = app_id.split("!")[-1] if app_id else ""
    best = None
    for app in root.iter():
        if _local(app.tag) != "Application":
            continue
        if want and app.get("Id") != want:
            continue
        for ve in app.iter():
            if _local(ve.tag) == "VisualElements":
                best = ve
                break
        if best is not None:
            break
    if best is None:
        return None
    bg = best.get("BackgroundColor")
    rels = [best.get(attr) for attr in _LOGO_ATTRS if best.get(attr)]
    # The logo may live in the package folder or in the sparse package's real location.
    roots = [install_dir]
    extra = external_location(install_dir)
    if extra and os.path.isdir(extra) and os.path.normcase(extra) != os.path.normcase(install_dir):
        roots.append(extra)
    for base in roots:
        for rel in rels:
            found = _pick(os.path.join(base, rel.replace("/", os.sep).replace("\\", os.sep)))
            if found:
                col = bg if bg and bg.lower() != "transparent" and re.match(r"^#?[0-9a-fA-F]{6}$", bg) else None
                if col and not col.startswith("#"):
                    col = "#" + col
                return StoreLogo(found, col)
    return None
