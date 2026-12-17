"""Result list model + painter, and the icon provider (including real Store-app logos)."""
from __future__ import annotations

import os
import logging
import threading
import time
import zlib
from dataclasses import dataclass

from PySide6.QtCore import QAbstractListModel, QFileInfo, QMimeData, QModelIndex, QRectF, QSize, Qt, QUrl
from PySide6.QtGui import QColor, QFont, QFontMetrics, QIcon, QImage, QLinearGradient, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QFileIconProvider, QStyle, QStyledItemDelegate

from ..core import msix
from ..core.models import ActionType, Kind, Mode, Result
from ..core.textextract import ext_of
from . import icons, theme, winicon
from .glass import paint_glass

ROW_ROLE = Qt.ItemDataRole.UserRole + 1
log = logging.getLogger(__name__)

# Public geometry aliases read from the astryx-vocabulary tokens in theme.py.
ROW_PAD_X = theme.ROW_PAD_X
ROW_RADIUS = theme.ROW_RADIUS
ICON_TILE = theme.ICON_TILE
HOVER_ALPHA = theme.HOVER_ALPHA
SELECTED_TINT_ALPHA = theme.SELECTED_TINT_ALPHA


def selection_tint():
    """The keyboard-selection wash: accent tinted over the panel."""
    return theme.qcolor("ACCENT", theme.SELECTED_TINT_ALPHA)


def elide_title(text: str, font: QFont, available: int) -> str:
    """Elide a row title on the right within the available pixels."""
    return QFontMetrics(font).elidedText(text, Qt.TextElideMode.ElideRight, max(0, int(available)))


def panel_paint(w, backdrop, mode: str, radius: float, src=None, flat: bool = False) -> None:
    p = QPainter(w)
    paint_glass(p, QRectF(w.rect()), backdrop, radius=radius, mode=mode, src=src, flat=flat)
    p.end()


# ----- icons
_provider = None
_pix_cache: dict[tuple, QPixmap] = {}
_store_missing: set[tuple[str, str]] = set()      # packages whose logo file could not be found
_TILE_COLORS = ["#d97757", "#b8bcc2", "#8f6bff", "#2ea67a", "#b8bcc2", "#d4a017", "#3aa0c8", "#7a8794"]
_CMD_COLORS = {"lock": "#b8bcc2", "sleep": "#7c6bff", "restart": "#e0903a", "shutdown": "#d9534f", "signout": "#b8bcc2",
               "empty_recycle_bin": "#7a8794", "dark_mode": "#d4a017",
               "play_pause": "#b8bcc2", "next_track": "#b8bcc2", "prev_track": "#b8bcc2", "mute": "#b8bcc2",
               "volume_up": "#2ea67a", "volume_down": "#2ea67a",
               "flush_dns": "#3aa0c8", "restart_explorer": "#e0903a", "task_manager": "#8f6bff", "battery_report": "#2ea67a",
               "terminal": "#3aa0c8", "command": "#3aa0c8"}


def clear_caches() -> None:
    """Drop every cached QPixmap / icon provider. Qt objects must be released *before* QApplication is
    destroyed; module-level caches outlive it and crash the interpreter on exit."""
    global _provider
    _pix_cache.clear(); _provider = None
    _store_missing.clear()
    icons._cache.clear()


def _new(size: int, dpr: float = 2.0) -> QPixmap:
    pm = QPixmap(int(size * dpr), int(size * dpr)); pm.setDevicePixelRatio(dpr); pm.fill(Qt.GlobalColor.transparent); return pm


def _tile_base(p: QPainter, size: int, color: str) -> None:
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    g = QLinearGradient(0, 0, 0, size)
    c = QColor(color); g.setColorAt(0, c.lighter(118)); g.setColorAt(1, c.darker(112))
    p.setBrush(g); p.setPen(Qt.PenStyle.NoPen)
    p.drawRoundedRect(QRectF(0, 0, size, size), size * 0.26, size * 0.26)


def _letter_tile(letter: str, seed: str, size: int) -> QPixmap:
    pm = _new(size); p = QPainter(pm)
    _tile_base(p, size, _TILE_COLORS[zlib.crc32(seed.encode()) % len(_TILE_COLORS)])
    f = QFont(); f.setBold(True); f.setPixelSize(int(size * 0.52)); p.setFont(f); p.setPen(QColor("white"))
    p.drawText(QRectF(0, 0, size, size), Qt.AlignmentFlag.AlignCenter, (letter or "?")[:1].upper())
    p.end(); return pm


def _glyph_tile(glyph: str, color: str, size: int) -> QPixmap:
    pm = _new(size); p = QPainter(pm); _tile_base(p, size, color)
    g = int(size * 0.62); p.drawPixmap(int((size - g) / 2), int((size - g) / 2), icons.glyph(glyph, g, "#ffffff")); p.end(); return pm


# ---- file-type tiles: a real logo mark per kind, drawn in the brand colour (no asset files).
# The letter tiles carry a whole brand wordmark (Word's "W", Excel's "X", PowerPoint's "P");
# picture, music, video, zip and code tiles reuse the vector glyphs already in the icon set.

_TYPE_TILES: dict[str, tuple[str, str, str | None]] = {}


def _register_type_tile(exts: tuple[str, ...], label: str, color: str, glyph: str | None) -> None:
    for e in exts:
        _TYPE_TILES[e] = (label, color, glyph)


_register_type_tile(
    ("doc", "docx", "docm", "dot", "dotx", "dotm", "rtf", "odt", "ott", "pages", "wps", "wpd"), "W", "#2b579a", None)
_register_type_tile(("xls", "xlsx", "xlsm", "xltx", "xlw"), "X", "#217346", None)
_register_type_tile(("ppt", "pptx", "pptm", "potx"), "P", "#d24726", None)
_register_type_tile(("pdf",), "PDF", "#d93025", None)
_register_type_tile(("png", "jpg", "jpeg", "gif", "bmp", "webp", "ico", "tif", "tiff", "svg"), "image", "#8f6bff", "image")
_register_type_tile(("mp3", "wav", "flac", "aac", "ogg", "m4a"), "music", "#c2410c", "music")
_register_type_tile(("mp4", "mkv", "avi", "mov", "wmv", "webm"), "video", "#3aa0c8", "video")
_register_type_tile(("zip", "jar", "tar", "gz", "rar", "7z"), "zip", "#d4a017", "zip")
_register_type_tile(("md", "markdown", "txt", "log", "rst", "tex", "latex"), "doc", "#7a8794", "doc")
_register_type_tile(("py", "js", "ts", "tsx", "jsx", "rs", "go", "c", "cpp", "h", "java", "kt", "rb",
                    "php", "swift", "sh", "sql", "css", "html", "json", "yaml", "yml", "toml", "xml",
                    "ini", "cfg", "conf", "bat", "ps1"), "code", "#7a8794", "terminal")
_register_type_tile(("otf", "ttf", "ttc", "woff", "woff2", "pfb", "pfa"), "font", "#7a5cc4", "doc")


def _file_tile(ext: str, size: int) -> QPixmap | None:
    """The brand file-type mark for ``ext``, or None when the kind is not on the map."""
    entry = _TYPE_TILES.get((ext or "").lower())
    if entry is None:
        return None
    label, color, glyph = entry
    if glyph is None:
        pm = _new(size); p = QPainter(pm); _tile_base(p, size, color)
        f = QFont(); f.setBold(True); f.setPixelSize(int(size * min(0.56, 1.15 / max(1, len(label)))))
        p.setFont(f); p.setPen(QColor("white"))
        p.drawText(QRectF(0, 0, size, size), Qt.AlignmentFlag.AlignCenter, label)
        p.end(); return pm
    return _glyph_tile(glyph, color, size)


def _store_logo(r: Result, size: int) -> QPixmap | None:
    path, app_id = r.details.get("Path", ""), r.details.get("ID", "")
    if not path or (path, app_id) in _store_missing:
        return None
    logo = msix.find_logo(path, app_id)
    if not logo:
        _store_missing.add((path, app_id))       # don't re-read the manifest on every paint
        return None
    src = QPixmap(logo.path)
    if src.isNull():
        _store_missing.add((path, app_id))
        return None
    pm = _new(size); p = QPainter(pm); p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform); p.setRenderHint(QPainter.RenderHint.Antialiasing)
    if logo.background:
        _tile_base(p, size, logo.background)
        inner = int(size * 0.66)
        p.drawPixmap(int((size - inner) / 2), int((size - inner) / 2), _fit(src, inner))
    else:
        p.drawPixmap(0, 0, _fit(src, size))
    p.end(); return pm


def _fit(src: QPixmap, size: int) -> QPixmap:
    out = src.scaled(int(size * 2), int(size * 2), Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
    out.setDevicePixelRatio(2.0)
    return out


_warm_lock = threading.Lock()
_warm_pending: list[str] = []
_warm_running = False
_warm_generation = 0


def warm_pending() -> bool:
    """True while icons are still being read in the background."""
    with _warm_lock:
        return bool(_warm_pending) or _warm_running


def warm_generation() -> int:
    """Bumped after each batch, so the list can repaint once more when warming finishes."""
    with _warm_lock:
        return _warm_generation


def _icon_locations(rows, limit: int = 48) -> list[str]:
    """The files worth reading icons from, for a batch of results or index entries.

    A shortcut's ``Icon`` value is preferred, but only when it names a real file: many
    shortcuts store ``",0"`` instead, which means "use the target's icon".  In that case
    (and when the icon location is missing) the resolved executable is the right source.
    Both are queued when they differ, so a broken icon resource still falls back cleanly.
    """
    locations: list[str] = []
    seen: set[str] = set()

    def add(location: str) -> None:
        key = os.path.normcase(os.path.expandvars(location.strip()))
        if key and key not in seen:
            seen.add(key)
            locations.append(location)

    # Resolve .lnk targets so we warm the real executable's icon instead of relying on
    # ExtractIconExW on the shortcut (which may not extract the target's icon).
    try:
        from ..plugins.app_index import _shortcut_resolver
        _resolver = _shortcut_resolver()
    except Exception:
        _resolver = None

    for r in rows[:limit]:
        details = getattr(r, "details", {}) or {}
        target = details.get("Target") or getattr(r, "target", "") or ""
        icon = (details.get("Icon") or "").strip()
        # If this is a .lnk without a resolved target, try to resolve it now.
        if target.lower().endswith(".lnk") and not details.get("Target") and _resolver is not None:
            try:
                info = _resolver(target)
                resolved = info.get("target", "")
                if resolved:
                    target = resolved
                if not icon and info.get("icon"):
                    icon = info.get("icon", "").strip()
            except Exception:
                pass
        if icon and winicon.is_usable(icon):
            add(icon)
        low = target.lower()
        if low.startswith("shell:"):
            add(target)                      # a Store or Start-menu app: the shell can draw its icon
        elif target and os.path.exists(target):
            add(target)                      # warm the resolved target's icon
    return locations


def warm_icons(rows, size: int = winicon.WARM_SIZE, limit: int = 48) -> None:
    """Pre-extract the icons of the rows that are about to be shown.

    Reading a program's icon takes a few milliseconds; doing it on a worker thread means the
    list can paint immediately the next time the same apps come up.  Accepts results or app
    index entries (anything with a ``target`` and ``details``).  Only one worker runs at a
    time: a newer request simply replaces the queue.
    """
    global _warm_running
    locations = _icon_locations(rows, limit)
    if not locations:
        return

    with _warm_lock:
        _warm_pending[:] = locations
        if _warm_running:
            return
        _warm_running = True

    def work():
        global _warm_running, _warm_generation
        com = winicon.com_initialize()         # the shell's icon calls need COM on this thread
        try:
            while True:
                time.sleep(0.4)                    # let the UI breathe before we start
                with _warm_lock:
                    todo, _warm_pending[:] = list(_warm_pending), []
                    if not todo:
                        _warm_running = False
                        return
                for location in todo:
                    try:
                        if location.lower().startswith("shell:"):
                            winicon.extract_shell_cached(location)
                        else:
                            winicon.extract(location, size)
                    except Exception:
                        log.debug("could not read the icon of %r", location, exc_info=True)   # skip it, keep going
                    time.sleep(0.004)              # yield the GIL between icons
                with _warm_lock:
                    _warm_generation += 1          # one final repaint can pick up the last icon
        except Exception:
            log.exception("icon warm-up stopped")
            with _warm_lock:
                _warm_running = False              # a stuck flag would stop every later warm-up
        finally:
            if com:
                winicon.com_uninitialize()
    threading.Thread(target=work, daemon=True, name="icon-warm").start()


def _icon_pixmap(image: QImage, size: int) -> QPixmap:
    """A pixmap that draws at ``size`` logical pixels, like every other icon in the list."""
    if image.width() != size * 2 or image.height() != size * 2:
        image = image.scaled(size * 2, size * 2, Qt.AspectRatioMode.KeepAspectRatio,
                             Qt.TransformationMode.SmoothTransformation)
    pm = QPixmap.fromImage(image)
    pm.setDevicePixelRatio(2.0)
    return pm


def _file_icon(path: str, size: int) -> QPixmap | None:
    """The icon of a real file or program.

    Qt's own file-icon provider hands out the generic white page for most programs on some
    Windows builds, so the icon is read straight from the file with the shell's extractor.
    Only already-extracted icons are used here: painting must never wait for the disk.
    """
    image = winicon.cached(path, size)
    if image is None or image.isNull():
        return None
    return _icon_pixmap(image, size)


def _shortcut_icon(r: Result, size: int) -> QPixmap | None:
    """The icon a shortcut points at, taken from its own icon location.

    Shell links (Control Panel, Run, File Explorer) and links to apps that were uninstalled
    have no usable target, but they still name the file that holds their picture — often a
    system DLL with a resource id (``%windir%\\system32\\imageres.dll,-27``).
    """
    location = r.details.get("Icon") or ""
    # Resolve the .lnk if we don't have an icon location yet.
    if not location and (r.details.get("Target") or r.target or "").lower().endswith(".lnk"):
        try:
            from ..plugins.app_index import _shortcut_resolver
            _res = _shortcut_resolver()
            _info = _res(r.details.get("Target") or r.target)
            location = (_info.get("icon") or "").strip()
        except Exception:
            pass
    if not location:
        return None
    image = winicon.cached(location, size)
    if image is None or image.isNull():
        return None
    return _icon_pixmap(image, size)


def _shell_app_icon(target: str, size: int) -> QPixmap | None:
    """The shell's own icon for a ``shell:AppsFolder\\...`` app (desktop programs have no package logo).

    Read by the warm-up worker; like every other icon here, only the finished copy is used while painting.
    """
    image = winicon.shell_cached(target, size)
    if image is None or image.isNull():
        return None
    return _icon_pixmap(image, size)


def _clipboard_thumbnail(path: str, size: int) -> QPixmap | None:
    """A small preview of a copied picture.

    The clipboard history shows the image itself, not a generic file icon, so the
    row is recognisable at a glance.
    """
    try:
        src = QPixmap(path)
        if src.isNull():
            return None
        side = max(src.width(), src.height())
        if side == 0:
            return None
        scaled = src.scaled(size, size, Qt.AspectRatioMode.KeepAspectRatio,
                            Qt.TransformationMode.SmoothTransformation)
        out = _new(size)
        p = QPainter(out)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.drawPixmap(int((size - scaled.width()) / 2), int((size - scaled.height()) / 2), scaled)
        p.end()
        return out
    except Exception:
        log.debug("couldn't build a clipboard thumbnail", exc_info=True)
        return None


def app_icon_pixmap(r: Result, size: int = 32) -> QPixmap:
    global _provider
    # For Start Menu shortcuts prefer the resolved .exe: Qt otherwise stamps the icon with
    # Windows' blue shortcut-arrow overlay, which looks out of place in a launcher. A .lnk
    # target is resolved here so the real executable's icon is used; if resolution fails the
    # shortcut's own Icon location is tried, then a clean letter tile.
    icon_target = r.details.get("Target") or r.target
    # Resolve .lnk targets so we use the real executable's icon, not the shortcut.
    if icon_target.lower().endswith(".lnk") and not r.details.get("Target"):
        try:
            from ..plugins.app_index import _shortcut_resolver
            _res = _shortcut_resolver()
            _info = _res(icon_target)
            if _info.get("target"):
                icon_target = _info["target"]
            elif _info.get("icon"):
                # Store the resolved icon location so _shortcut_icon can use it.
                pass
        except Exception:
            pass
    is_shortcut = (r.details.get("Target") or r.target).lower().endswith(".lnk")
    key = (r.kind, icon_target, size)
    if key in _pix_cache:
        return _pix_cache[key]
    pm: QPixmap | None = None
    if r.kind is Kind.FOLDER:
        pm = icons.glyph("folder_filled", size, theme.FOLDER)
    elif r.kind is Kind.CLIPBOARD:
        pm = _glyph_tile("clipboard", "#b8bcc2", size)
    elif r.kind is Kind.CALC:
        pm = _glyph_tile("calculator", "#b8bcc2", size)
    elif r.kind is Kind.WEB:
        pm = _letter_tile("G", "google", size)
    elif r.kind is Kind.AI:
        pm = _glyph_tile("sparkle", "#b8bcc2", size)
    elif r.action is ActionType.OPEN_NOTES:
        pm = icons.glyph("mark_tile", size, theme.ACCENT)
    elif r.kind is Kind.COMMAND:
        color = "#d9534f" if r.action.value == "kill_process" else _CMD_COLORS.get(r.target, "#7a8794")
        pm = _glyph_tile(r.details.get("glyph", "power"), color, size)
    elif r.kind is Kind.INFO:
        pm = icons.glyph(r.details.get("glyph", "info"), size, theme.ACCENT)
    elif r.kind is Kind.FEATURE:
        pm = icons.glyph(r.details.get("glyph", "sparkle"), size, theme.ACCENT)
    elif r.kind is Kind.APP and r.target.lower().startswith("shell:"):
        pm = _store_logo(r, size)
        if pm is None:                            # desktop programs, or a package without a logo file
            pm = _shell_app_icon(r.target, size)
    elif r.details.get("image") and r.target.lower().endswith((".png", ".jpg", ".jpeg", ".bmp", ".gif")):
        # A picture that was copied: show the picture, not a file icon.
        pm = _clipboard_thumbnail(r.target, size)
    elif r.kind is Kind.FILE and (tile := _file_tile(ext_of(icon_target), size)) is not None:
        # A known document/picture kind gets its brand mark, so a .docx shows Word's mark even
        # when Office itself is not installed (no shell icon to fall back on).
        pm = tile
    elif r.kind is Kind.FILE and os.path.exists(icon_target):
        # Qt's provider is fast and correct for ordinary files, but extracting
        # from some files (executables, shell links) can block for hundreds of ms.
        # Only use an already-cached icon here; warm_icons fills the cache in
        # the background so the letter tile is replaced on the next repaint.
        image = winicon.cached(icon_target, size)
        if image is not None and not image.isNull():
            pm = _icon_pixmap(image, size)
    elif r.kind is Kind.APP and os.path.exists(icon_target):
        # For programs the shell's own extractor gives the real logo.  .lnk files are included:
        # ExtractIconExW reads the target's clean icon (without the shortcut-arrow overlay).
        pm = _file_icon(icon_target, size)
        # Synchronous extraction from a .exe can take hundreds of ms; rely on warm_icons
        # to populate the cache in the background instead of blocking the UI thread.
    if pm is None and r.kind is Kind.APP:
        pm = _shortcut_icon(r, size)              # the shortcut's own icon location
    placeholder = pm is None
    if placeholder:
        pm = icons.glyph("doc", size, theme.MUTED) if r.kind is Kind.FILE else _letter_tile(r.title, r.title, size)
    # An app icon may still be warming on the worker thread (a package logo is read at once,
    # the shell's own icon is not).  Caching the placeholder would keep the letter tile on
    # screen forever, even after the real artwork had been read.
    # .lnk files (APP or FILE) are never cached as placeholders: their icon is warmed on a
    # background thread, so the row must be free to pick up the real artwork on the next paint.
    is_lnk = icon_target.lower().endswith(".lnk")
    if not (placeholder and (r.kind is Kind.APP or (r.kind is Kind.FILE and is_lnk))):
        _pix_cache[key] = pm
    return pm


# ----- drag out of the list
DRAG_THUMB = 48                                    # logical size of the picture that follows the cursor
APP_MIME = "application/x-pcassistant-app"         # carries an app's launch target to another launcher
_DRAGGABLE = (Kind.APP, Kind.FILE, Kind.FOLDER)


def is_draggable(r: Result | None) -> bool:
    """Only files, folders and apps can be dragged out: commands, web searches, answers and headings cannot."""
    return r is not None and r.kind in _DRAGGABLE and bool((r.target or "").strip())


def drag_mime(r: Result | None) -> QMimeData | None:
    """What a dragged row carries, or None when the row cannot be dragged.

    Files and folders carry their path as a ``text/uri-list`` (Explorer and most apps accept that).
    Apps carry their launch target: the path for a program, ``shell:AppsFolder\\...`` for a Store or
    Start-menu app, as plain text and as ``APP_MIME``.  A program that is a real file also carries its
    path as a uri-list.  A file or folder that no longer exists has nothing to carry.
    """
    if not is_draggable(r):
        return None
    target = r.target.strip()
    md = QMimeData()
    if r.kind is Kind.APP:
        md.setText(target)
        md.setData(APP_MIME, target.encode("utf-8"))
        if not target.lower().startswith("shell:") and os.path.exists(target):
            md.setUrls([QUrl.fromLocalFile(target)])
        return md
    if not os.path.exists(target):
        return None
    md.setUrls([QUrl.fromLocalFile(target)])
    md.setText(target)
    return md


def _read_icon_for_drag(r: Result) -> None:
    """Read the icon now when the background warm-up has not got to it yet.

    This runs once, when a drag starts (the person is holding the button, so a few milliseconds are fine),
    never while painting.
    """
    target = (r.details.get("Target") or r.target or "").strip()
    try:
        if target.lower().endswith(".lnk"):
            # A shortcut carries the real program's icon, not the shortcut's own arrow overlay.
            from ..plugins.app_index import _shortcut_resolver
            resolver = _shortcut_resolver()
            target = (resolver(target).get("target", "") if resolver is not None else "").strip()
        if target.lower().startswith("shell:"):
            if winicon.shell_cached(target, DRAG_THUMB) is None:
                winicon.extract_shell_cached(target)
        elif r.kind in (Kind.APP, Kind.FILE) and os.path.exists(target):
            if winicon.cached(target, DRAG_THUMB) is None:
                winicon.extract(target, winicon.WARM_SIZE)
    except Exception:
        log.debug("could not read the icon of %r for a drag", target, exc_info=True)


def drag_pixmap(r: Result, size: int = DRAG_THUMB) -> QPixmap:
    """The picture under the cursor while dragging: the row's own icon (app, file or folder), centred on a
    transparent square.  Never empty: a row without an icon gets the same tile or glyph the list shows."""
    _read_icon_for_drag(r)
    src = app_icon_pixmap(r, size)
    out = _new(size)
    if src is not None and not src.isNull():
        fitted = _fit(src, size)
        p = QPainter(out)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        p.drawPixmap(int((size - fitted.width() / 2) / 2), int((size - fitted.height() / 2) / 2), fitted)
        p.end()
    return out


# ----- model
@dataclass
class Row:
    header: str = ""
    result: Result | None = None


class ResultModel(QAbstractListModel):
    def __init__(self):
        super().__init__()
        self.rows: list[Row] = []
        self.searched = False

    def set_results(self, results: list[Result], sections: bool = False, searched: bool = False) -> None:
        """Build the rows, with a heading for each group of results.

        The headings are the ones in the reference: *Best Match* for the row that
        stands out, then a heading per kind (Apps, Files, Commands, ...).  They are
        only added for a real search: the home view and a folder listing keep the
        plain rows they always had.
        """
        rows: list[Row] = []
        last = None
        for r in results:
            if r.section and r.section != last:
                rows.append(Row(header=r.section))
            last = r.section
            rows.append(Row(result=r))
        if sections and rows and not any(r.section for r in results):
            rows = self._add_headings(rows, results)
        self.beginResetModel(); self.rows = rows; self.searched = bool(searched); self.endResetModel()

    def _add_headings(self, rows: list[Row], results: list[Result]) -> list[Row]:
        """Put a heading in front of each group, and mark the best match."""
        if not results or any(r.section for r in results):
            return rows                    # the home view brings its own headings
        out: list[Row] = []
        best = results[0]
        if best.kind is not Kind.CALC:      # the calculator card speaks for itself
            out.append(Row(header="Best Match"))
            out.append(Row(result=best))
        else:
            out.append(Row(result=best))
        current = None
        for r in results[1:]:
            label = {
                Kind.APP: "Apps", Kind.FILE: "Files", Kind.FOLDER: "Folders",
                Kind.COMMAND: "Commands", Kind.WEB: "Web", Kind.CLIPBOARD: "Clipboard",
                Kind.AI: "Answers", Kind.CALC: "Calculator", Kind.INFO: "",
            }.get(r.kind, "")
            if label and label != current:
                out.append(Row(header=label))
                current = label
            out.append(Row(result=r))
        return out

    def rowCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self.rows)

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if role == ROW_ROLE and index.isValid():
            return self.rows[index.row()]
        return None

    def flags(self, index):
        if self.rows[index.row()].header:
            return Qt.ItemFlag.ItemIsEnabled
        return Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable

    def result_at(self, row: int) -> Result | None:
        return self.rows[row].result if 0 <= row < len(self.rows) else None

    def first_result(self) -> Result | None:
        """The first result row, skipping the headings."""
        return next((r.result for r in self.rows if r.result is not None), None)

    def first_selectable(self) -> int:
        return next((i for i, r in enumerate(self.rows) if r.result), -1)


# ----- painter
def _font(px: int, bold: bool = False) -> QFont:
    f = QFont(); f.setFamilies([s.strip() for s in theme.FONT.split(",")]); f.setPixelSize(px); f.setBold(bold); return f


class ResultDelegate(QStyledItemDelegate):
    """Paints row *content* only. The selection 'glass bead' is drawn (and animated) by SmoothListView."""
    H_HEADER, H_ROW, H_CALC, H_WEB = 30, 52, 86, 46
    # the compact floating window: the reference's bigger, roomier rows
    H_HEADER_S, H_ROW_S, H_CALC_S, H_WEB_S = 26, 64, 112, 52
    # the two row sizes: icon, title and subtitle
    ICON, ICON_S = 34, 40
    TITLE, TITLE_S = theme.ROW_TITLE_PX, 16
    SUB, SUB_S = theme.ROW_SUBTITLE_PX, 12

    def __init__(self, parent=None):
        super().__init__(parent)
        self.compact = False

    def set_compact(self, on: bool) -> None:
        self.compact = bool(on)

    def row_height(self) -> int:
        """The height of one result row (the compact window uses the reference's taller ones)."""
        return self.H_ROW_S if self.compact else self.H_ROW

    def height_of(self, row) -> int:
        """The height of one row: a heading, a result, or the calculator card."""
        if row.header:
            return self.H_HEADER_S if self.compact else self.H_HEADER
        k = row.result.kind
        if self.compact:
            if k is Kind.CALC:
                return self.H_CALC_S
            if k in (Kind.WEB, Kind.AI) and not row.result.subtitle:
                return self.H_WEB_S
            return self.H_ROW_S
        return (self.H_CALC if k is Kind.CALC
                else self.H_WEB if k in (Kind.WEB, Kind.AI) and not row.result.subtitle
                else self.H_ROW)

    def sizeHint(self, option, index):
        row: Row = index.data(ROW_ROLE)
        return QSize(0, self.height_of(row))

    def paint(self, p: QPainter, option, index):
        row: Row = index.data(ROW_ROLE)
        p.save(); p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = option.rect
        reveal_for = getattr(self.parent(), "reveal_for", None)
        if callable(reveal_for):
            reveal = reveal_for(index.row())
            if reveal < 0.999:
                p.setOpacity(max(0.0, reveal))
                p.translate(0, (1.0 - reveal) * 7.0)
        if row.header:
            p.setFont(_font(11, True)); p.setPen(QColor(theme.HEADER))
            fm = QFontMetrics(p.font())
            p.drawText(r.adjusted(22, 8, -16, 0), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop,
                       fm.elidedText(row.header, Qt.TextElideMode.ElideRight, r.width() - 44))
            p.restore(); return

        res = row.result
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        box = QRectF(r).adjusted(4, 1, -4, -1)
        searched = bool(getattr(index.model(), "searched", False))
        if selected and searched:
            p.setBrush(selection_tint()); p.setPen(Qt.PenStyle.NoPen)
            p.drawRoundedRect(box, ROW_RADIUS, ROW_RADIUS)
        if res.kind is Kind.CALC:
            self._paint_calc(p, box, res)
        else:
            self._paint_row(p, box, res, selected)
        p.restore()

    @staticmethod
    def _paint_keycap(p: QPainter, rect: QRectF, label: str):
        p.setBrush(theme.qcolor("TEXT", 30)); p.setPen(QPen(theme.qcolor("TEXT", 34), 1))
        p.drawRoundedRect(rect, 5, 5)
        p.setFont(_font(10, True)); p.setPen(QColor(theme.TEXT))
        p.drawText(rect, Qt.AlignmentFlag.AlignCenter, label)

    def _paint_row(self, p: QPainter, box: QRectF, res: Result, selected: bool):
        big = self.compact
        icon_size = self.ICON_S if big else self.ICON
        title_size = self.TITLE_S if big else self.TITLE
        sub_size = self.SUB_S if big else self.SUB
        left = box.left() + ROW_PAD_X
        size = icon_size if res.kind in (Kind.APP, Kind.FOLDER, Kind.FILE) else (
            icon_size - 4 if big else ICON_TILE)
        if res.kind in (Kind.COMMAND, Kind.CLIPBOARD, Kind.QUICK):
            size = icon_size
        if res.kind is Kind.WEB:
            size = icon_size - 6
        if res.kind is Kind.QUICK:
            pm = icons.glyph(res.details.get("glyph", "bolt"), int(size * 0.62), theme.MUTED)
            p.drawPixmap(int(left), int(box.center().y() - size / 2), pm)
        else:
            pm = app_icon_pixmap(res, size)
            p.drawPixmap(int(left), int(box.center().y() - size / 2), pm)
        tx = int(left + size + (14 if big else 13))

        subtitle = res.subtitle or (res.badge if res.kind is Kind.APP else "")
        right_w = 0
        if res.kind is Kind.QUICK:
            # A quick action: its name on the left, its shortcut on the right.
            p.setFont(_font(title_size)); p.setPen(QColor(theme.TEXT))
            # A quick action's name is elided: a long label must never run under its shortcut.
            room = max(40, int(box.right() - tx - 100))
            p.drawText(QRectF(tx, box.top(), room, box.height()), Qt.AlignmentFlag.AlignVCenter,
                       QFontMetrics(p.font()).elidedText(res.title, Qt.TextElideMode.ElideRight, room))
            shortcut = res.details.get("shortcut", "")
            if shortcut:
                p.setFont(_font(sub_size, True))
                w = QFontMetrics(p.font()).horizontalAdvance(shortcut)
                p.setPen(QColor(theme.MUTED))
                p.drawText(QRectF(box.right() - 18 - w, box.top(), w, box.height()),
                           Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, shortcut)
            return
        if selected:
            label = {Kind.FOLDER: "Browse", Kind.CLIPBOARD: "Copy", Kind.AI: "Ask",
                     Kind.COMMAND: "Run"}.get(res.kind, "⏎")
            width = max(34, QFontMetrics(_font(10, True)).horizontalAdvance(label) + 14)
            self._paint_keycap(p, QRectF(box.right() - 14 - width, box.center().y() - 11, width, 22), label)
            right_w = int(width) + 28
            # The extra shortcuts sit just left of the action cap, like the reference — but they
            # stop before the title: on a narrow row the caps would otherwise run off the left edge.
            hints = list(getattr(self.parent(), "row_hints", []) or [])
            x = box.right() - 14 - width - 8
            floor = tx + 80
            for cap_text in reversed(hints):
                p.setFont(_font(10, True))
                cw = QFontMetrics(p.font()).horizontalAdvance(cap_text) + 14
                if x - cw < floor:
                    break
                self._paint_keycap(p, QRectF(x - cw, box.center().y() - 10, cw, 20), cap_text)
                x -= cw + 6
                right_w += int(cw) + 6
        elif res.kind in (Kind.APP, Kind.FILE, Kind.FOLDER):
            p.drawPixmap(int(box.right() - 30), int(box.center().y() - 10),
                         icons.glyph("chevron_right", 19 if big else 17, theme.MUTED))
            right_w = 42
        elif res.badge:
            p.setFont(_font(11)); p.setPen(QColor(theme.TEXT if selected else theme.MUTED))
            fm = QFontMetrics(p.font())
            # Never more than 40% of the row: a long badge must not squeeze the title to nothing.
            w = min(fm.horizontalAdvance(res.badge), int(box.width() * 0.4))
            p.drawText(QRectF(box.right() - 14 - w, box.top(), w, box.height()),
                       Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight,
                       fm.elidedText(res.badge, Qt.TextElideMode.ElideRight, w))
            right_w = int(w) + 28

        avail = max(24, int(box.right() - right_w - tx))
        if res.kind is Kind.WEB:
            self._paint_quoted(p, res, tx, box, avail, "Search the web for “"); return
        if res.kind is Kind.AI and not res.subtitle and res.details.get("mode", "ask") == "ask" and res.details.get("query"):
            self._paint_quoted(p, res, tx, box, avail, "Ask Gemini “"); return
        p.setFont(_font(title_size)); p.setPen(QColor(theme.TEXT))
        title = elide_title(res.title, p.font(), avail)
        if subtitle:
            p.drawText(QRectF(tx, box.top() + 5, avail, int(title_size * 1.5)),
                       Qt.AlignmentFlag.AlignVCenter, title)
            p.setFont(_font(sub_size)); p.setPen(QColor(theme.TEXT if selected else theme.MUTED))
            sub = QFontMetrics(p.font()).elidedText(subtitle, Qt.TextElideMode.ElideMiddle, avail)
            p.drawText(QRectF(tx, box.center().y() + 2, avail, int(sub_size * 1.7)),
                       Qt.AlignmentFlag.AlignVCenter, sub)
        else:
            p.drawText(QRectF(tx, box.top(), avail, box.height()), Qt.AlignmentFlag.AlignVCenter, title)

    def _paint_quoted(self, p: QPainter, res: Result, tx: int, box: QRectF, avail: int, pre: str):
        q = res.details.get("query", "")
        p.setFont(_font(theme.ROW_TITLE_PX)); fm = QFontMetrics(p.font()); p.setPen(QColor(theme.TEXT))
        # The prefix never takes more than the left half, so a narrow row still shows the query.
        before = fm.elidedText(pre, Qt.TextElideMode.ElideRight, max(20, int(avail * 0.45)))
        p.drawText(QRectF(tx, box.top(), avail, box.height()), Qt.AlignmentFlag.AlignVCenter, before)
        x = tx + fm.horizontalAdvance(before)
        p.setFont(_font(theme.ROW_TITLE_PX, True)); p.setPen(QColor(theme.ACCENT)); fmb = QFontMetrics(p.font())
        end = fm.horizontalAdvance("”")
        qt = fmb.elidedText(q, Qt.TextElideMode.ElideRight, max(20, tx + avail - x - end))
        p.drawText(QRectF(x, box.top(), avail, box.height()), Qt.AlignmentFlag.AlignVCenter, qt)
        x += fmb.horizontalAdvance(qt)
        p.setFont(_font(theme.ROW_TITLE_PX)); p.setPen(QColor(theme.TEXT))
        p.drawText(QRectF(x, box.top(), end + 2, box.height()), Qt.AlignmentFlag.AlignVCenter, "”")

    def _paint_calc(self, p: QPainter, box: QRectF, res: Result):
        """The answer card: the calculator, the number, and the equation under it."""
        card = box.adjusted(4, 4, -4, -4)
        big = self.compact
        p.setBrush(theme.qcolor("TEXT", 10)); p.setPen(QPen(theme.qcolor("BORDER", 60), 1))
        p.drawRoundedRect(card, 12, 12)

        icon = 40 if big else 38
        x = card.left() + (18 if big else 16)
        icon_y = card.top() + (16 if big else 14)
        p.drawPixmap(int(x), int(icon_y), icons.glyph("calculator", icon, theme.ACCENT))

        tx = x + icon + (18 if big else 16)
        avail = int(card.right() - tx - 18)
        big_text = (res.big_text or res.target).removeprefix("= ").strip()
        p.setFont(_font(30 if big else 25)); p.setPen(QColor(theme.TEXT))
        shown = QFontMetrics(p.font()).elidedText(big_text, Qt.TextElideMode.ElideRight, avail)
        p.drawText(QRectF(tx, card.top() + (12 if big else 10), avail, int(38 if big else 34)),
                   Qt.AlignmentFlag.AlignVCenter, shown)

        equation = res.details.get("equation") or f"{res.title} = {big_text}"
        p.setFont(_font(14 if big else 12)); p.setPen(QColor(theme.MUTED))
        expr = QFontMetrics(p.font()).elidedText(equation, Qt.TextElideMode.ElideRight, avail)
        p.drawText(QRectF(tx, card.top() + (48 if big else 46), avail, int(20 if big else 17)),
                   Qt.AlignmentFlag.AlignVCenter, expr)
