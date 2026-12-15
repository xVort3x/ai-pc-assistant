"""Right-hand details panel (Ctrl+I): a big icon, the title, the actions with their keys, and the facts.

Laid out like the reference: a centred icon and name, one row per action with the shortcut drawn as
key caps, a hairline, then an information table (Path / Version / Type, or Size / Created / Modified for
a file). Flat dark panel; it never takes the keyboard focus.
"""
from __future__ import annotations

import os
from datetime import datetime
from typing import Callable

from PySide6.QtCore import QEasingCurve, QRect, Qt, QVariantAnimation, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QGuiApplication, QPainter
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from ..core.actions import ActionSpec, actions_for
from ..core.models import Kind, Result
from . import icons, theme
from .glass import RADIUS
from .panel_anim import fade_in, slide_in
from .placement import side_panel_position
from .widgets import app_icon_pixmap, panel_paint

_TYPE = {"Store app": "Store application (MSIX)", "Application": "Application"}
_FILE_TYPES = {
    "pdf": "PDF Document", "doc": "Word Document", "docx": "Word Document", "xls": "Excel Workbook",
    "xlsx": "Excel Workbook", "ppt": "PowerPoint Presentation", "pptx": "PowerPoint Presentation",
    "txt": "Text Document", "md": "Markdown Document", "csv": "CSV File", "json": "JSON File",
    "png": "PNG Image", "jpg": "JPEG Image", "jpeg": "JPEG Image", "gif": "GIF Image", "bmp": "Bitmap Image",
    "webp": "WebP Image", "zip": "ZIP Archive", "rar": "RAR Archive", "7z": "7-Zip Archive",
    "mp3": "MP3 Audio", "wav": "WAV Audio", "mp4": "MP4 Video", "mkv": "MKV Video", "py": "Python Source",
    "js": "JavaScript Source", "html": "HTML Document", "exe": "Application", "lnk": "Shortcut",
}
_ACTION_GLYPH = {
    "open": "open", "run_admin": "lock", "reveal": "folder", "copy_path": "copy", "pin": "pin", "unpin": "pin",
    "remove_recent": "trash", "zip": "zip", "extract": "zip", "size": "disk", "dupes": "copy",
    "terminal": "terminal", "ai_summarize": "sparkle", "ai_explain": "sparkle", "ai_translate": "translate",
    "shortcut": "keyboard", "open_in_vscode": "command", "open_in_terminal": "terminal",
    "copy_result": "copy", "switch_device": "volume", "focus_window": "open",
}
_KEY_WORDS = {"⏎": "Enter"}
_MUTED_ICON = "#d0d0d0"
_VALUE_WIDTH = 270


def _type_label(r: Result) -> str:
    if r.kind is Kind.FOLDER:
        return "File Folder"
    if r.kind is Kind.FILE:
        ext = os.path.splitext(r.target)[1].lstrip(".").lower()
        return _FILE_TYPES.get(ext, f"{ext.upper()} File" if ext else "File")
    return _TYPE.get(r.badge, r.badge or r.subtitle.split(" · ")[0] or r.kind.value.title())


def _human_size(n: int) -> str:
    size = float(n)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if size < 1024 or unit == "TB":
            return f"{int(size)} B" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024
    return f"{n} B"


def _file_facts(path: str) -> dict:
    """Size / Created / Modified straight from the disk; cheap, and empty when the file is gone."""
    try:
        st = os.stat(path)
    except OSError:
        return {}
    facts = {"Modified": datetime.fromtimestamp(st.st_mtime).strftime("%a, %d %b"),
             "Created": datetime.fromtimestamp(st.st_ctime).strftime("%a, %d %b")}
    if os.path.isfile(path):
        facts["Size"] = _human_size(st.st_size)
    return facts


def _h(text: str) -> QLabel:
    l = QLabel(text); l.setStyleSheet(f"color:{theme.HEADER};font-size:11px;font-weight:600;")
    l.setContentsMargins(8, 0, 0, 0)
    return l


def _keycap(text: str) -> QLabel:
    k = QLabel(text); k.setObjectName("key")
    k.setStyleSheet("background: rgba(255,255,255,0.08); border: 1px solid rgba(255,255,255,0.06);"
                    "border-radius: 6px; padding: 3px 8px; font-size: 12px; font-weight: 600; color: #dedede;")
    return k


class _HoverRow(QWidget):
    """A row that paints a rounded highlight while the cursor is over it.

    A plain QWidget ignores stylesheet backgrounds unless WA_StyledBackground is set, which is why the old
    stylesheet-based hover never showed. Painting it directly always works, and child labels are made
    transparent to the mouse so moving across them never flickers the highlight.
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self._hovered = False
        self._glow = 0.0
        self._glow_anim = QVariantAnimation(self)
        self._glow_anim.setDuration(110)
        self._glow_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._glow_anim.valueChanged.connect(self._on_glow)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setMouseTracking(True)

    def _passthrough(self):
        for child in self.findChildren(QLabel):
            child.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

    def _target_glow(self) -> float:
        return 1.0 if self._hovered else 0.0

    def _animate_glow(self):
        target = self._target_glow()
        self._glow_anim.stop()
        if abs(target - self._glow) < 0.01:
            self._glow = target; self.update(); return
        self._glow_anim.setStartValue(self._glow); self._glow_anim.setEndValue(target)
        self._glow_anim.start()

    def _on_glow(self, v):
        self._glow = float(v); self.update()

    def enterEvent(self, e):
        self._hovered = True; self._animate_glow()
        super().enterEvent(e)

    def leaveEvent(self, e):
        self._hovered = False; self._animate_glow()
        super().leaveEvent(e)

    def paintEvent(self, e):
        if self._glow > 0.01:
            p = QPainter(self); p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(theme.qcolor("TEXT", int(30 * self._glow)))
            p.drawRoundedRect(self.rect(), 8, 8)
        super().paintEvent(e)


class _ActionRow(_HoverRow):
    """A clickable action line: icon and label on the left, the shortcut as key caps on the right."""

    activated = Signal(str)

    def __init__(self, spec: ActionSpec, parent=None):
        super().__init__(parent)
        self.action_id = spec.id
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        h = QHBoxLayout(self); h.setContentsMargins(8, 6, 8, 6); h.setSpacing(14)
        ic = QLabel(); ic.setPixmap(icons.glyph(_ACTION_GLYPH.get(spec.id, "bolt"), 18, _MUTED_ICON))
        ic.setFixedWidth(22)
        a = QLabel(spec.label); a.setStyleSheet(f"color:{theme.TEXT};font-size:14px;")
        h.addWidget(ic); h.addWidget(a); h.addStretch()
        if spec.shortcut:
            keys = [k for k in spec.shortcut.replace("⏎", "+⏎").replace("++", "+").split("+") if k]
            for key in keys:
                h.addWidget(_keycap(_KEY_WORDS.get(key, key)))
        self._passthrough()

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton and self.rect().contains(e.position().toPoint()):
            self.activated.emit(self.action_id)
        super().mouseReleaseEvent(e)


def _row(left: str, right: str, muted_left: bool = False, tip: str = "") -> QWidget:
    """An Information line: a muted name, then the value; the full value is the tooltip."""
    w = _HoverRow(); h = QHBoxLayout(w); h.setContentsMargins(8, 4, 8, 4); h.setSpacing(0)
    if tip:
        w.setToolTip(tip)
    a = QLabel(left); b = QLabel(right)
    a.setFixedWidth(84)
    a.setStyleSheet(f"color:{theme.MUTED if muted_left else theme.TEXT};font-size:12px;")
    b.setStyleSheet(f"color:{theme.TEXT if muted_left else theme.MUTED};font-size:12px;")
    b.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
    h.addWidget(a); h.addWidget(b, 1)
    w._passthrough()
    return w


class DetailsPanel(QWidget):
    WIDTH = 440

    def __init__(self):
        super().__init__(None, Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint
                         | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setFixedWidth(self.WIDTH)
        self.setStyleSheet(theme.QSS)
        self.backdrop, self.mode = None, "solid"
        self.animate = True                              # off in synchronous tests / reduced motion
        self.on_action: Callable[[str], None] | None = None
        outer = QVBoxLayout(self); outer.setContentsMargins(0, 0, 0, 0); outer.setSpacing(0)
        self._content = QWidget(self)
        outer.addWidget(self._content)
        self._lay = QVBoxLayout(self._content); self._lay.setContentsMargins(22, 26, 22, 20); self._lay.setSpacing(2)

    def paintEvent(self, _e):
        panel_paint(self, None, "solid", RADIUS)

    def _clear(self):
        while self._lay.count():
            it = self._lay.takeAt(0)
            if it.widget():
                wd = it.widget(); wd.hide(); wd.setParent(None); wd.deleteLater()

    def fill(self, r: Result, *, pinned: bool, is_recent: bool, uses: tuple[int, str]):
        self._clear()
        is_item = r.kind in (Kind.FILE, Kind.FOLDER)

        # ---- the big icon, the name and what it is
        ic = QLabel(); ic.setPixmap(app_icon_pixmap(r, 64)); ic.setAlignment(Qt.AlignmentFlag.AlignCenter)
        t = QLabel(r.title); t.setStyleSheet("font-size:19px;font-weight:600;")
        t.setAlignment(Qt.AlignmentFlag.AlignCenter); t.setWordWrap(True)
        sub = QLabel(_type_label(r)); sub.setStyleSheet(f"color:{theme.MUTED};font-size:13px;")
        sub.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._lay.addWidget(ic); self._lay.addSpacing(10)
        self._lay.addWidget(t); self._lay.addWidget(sub); self._lay.addSpacing(22)

        # ---- the actions (a file or folder gets an Open button instead of the Open row)
        for a in actions_for(r, pinned=pinned, is_recent=is_recent):
            if is_item and a.id == "open":
                continue
            row = _ActionRow(a)
            row.activated.connect(self._activate)
            self._lay.addWidget(row)
        self._lay.addSpacing(12)
        sep = QFrame(); sep.setObjectName("sep"); sep.setFixedHeight(1)
        self._lay.addWidget(sep); self._lay.addSpacing(10)

        # ---- the facts
        info = {k: v for k, v in r.details.items()
                if k in ("Version", "Architecture", "Path", "ID", "Modified", "Size", "Created")}
        if is_item:
            for k, v in _file_facts(r.target).items():
                info.setdefault(k, v)
            info.setdefault("Path", r.target)
        elif r.kind is Kind.APP and "Path" not in info:
            info["Path"] = r.details.get("Target") or r.target
        info["Type"] = _type_label(r)
        count, last = uses
        if r.kind is Kind.APP:
            info["Uses"] = str(count)
            if last:
                info["Last used"] = datetime.fromisoformat(last).strftime("%d/%m/%Y %H:%M")
        order = ["Path", "Version", "Type", "Architecture", "ID", "Size", "Created", "Modified", "Uses", "Last used"]
        for k in sorted(info, key=lambda k: order.index(k) if k in order else 99):
            self._lay.addWidget(_row(k, self._elide(str(info[k])), True, tip=str(info[k])))

        if is_item:
            self._lay.addSpacing(12)
            open_btn = QPushButton("  Open"); open_btn.setObjectName("secondary")
            open_btn.setIcon(icons.glyph("open", 16, _MUTED_ICON))
            open_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            open_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            open_btn.clicked.connect(lambda: self._activate("open"))
            self._lay.addWidget(open_btn)
        self._lay.addStretch()
        self.adjustSize()
        if self.isVisible() and self.animate:
            fade_in(self._content, True, 110, start=0.5)

    def _activate(self, action_id: str):
        if callable(self.on_action):
            self.on_action(action_id)

    def show_beside(self, main: QRect, mode: str, animate: bool = False):
        """Place next to the launcher (flipping to its left near a screen edge) and show."""
        scr = QGuiApplication.screenAt(main.center()) or QGuiApplication.primaryScreen()
        self.mode = mode
        pos = side_panel_position(main, self.size(), scr.availableGeometry())
        slide_in(self, pos, animate and not self.isVisible())   # settle once, not on every selection
        self.show(); self.update()

    @staticmethod
    def _elide(v: str) -> str:
        """Middle-elide a long value so it fits the value column; the tooltip keeps the whole thing."""
        f = QFont(); f.setPixelSize(12)
        return QFontMetrics(f).elidedText(v, Qt.TextElideMode.ElideMiddle, _VALUE_WIDTH)
