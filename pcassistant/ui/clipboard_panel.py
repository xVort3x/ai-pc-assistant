"""The clipboard history window: a grouped list on the left, a large preview on the right.

Entries are grouped under Today / Yesterday / date headings.  Selecting one shows it in the
preview pane (a picture is shown as a picture) with an Information table underneath.
Enter, double-click or the Copy button puts the entry back on the clipboard.
"""
from __future__ import annotations

import os
from datetime import datetime, timedelta

from PySide6.QtCore import QRect, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFontMetrics, QGuiApplication, QPainter, QPixmap
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QLineEdit, QPushButton, QGridLayout, QScrollArea,
                               QVBoxLayout, QWidget)

from ..core.clipboard import ClipItem, ClipboardHistory
from . import icons, theme
from .glass import RADIUS
from .panel_anim import make_movable, slide_in
from .placement import quicklook_position
from .widgets import panel_paint

WIDTH, HEIGHT = 460, 620
THUMB = 40
IMAGE_W, IMAGE_H = 380, 220        # a copied picture is shown large, so it can be recognised
MAX_H = 620
_PICTURE_CACHE: dict[tuple[str, float, int, int], QPixmap] = {}


def _scaled_picture(path: str, width: int, height: int) -> QPixmap:
    """A scaled copy of a picture, cached: the history is repainted often."""
    try:
        stamp = os.path.getmtime(path)
    except OSError:
        return QPixmap()
    key = (path, stamp, width, height)
    pm = _PICTURE_CACHE.get(key)
    if pm is None:
        pm = QPixmap(path)
        if not pm.isNull():
            pm = pm.scaled(width, height, Qt.AspectRatioMode.KeepAspectRatio,
                           Qt.TransformationMode.SmoothTransformation)
        if len(_PICTURE_CACHE) > 64:
            _PICTURE_CACHE.clear()
        _PICTURE_CACHE[key] = pm
    return pm


def _ago(ts: float) -> str:
    if not ts:
        return ""
    delta = max(0, datetime.now().timestamp() - ts)
    if delta < 60:
        return "just now"
    if delta < 3600:
        return f"{int(delta // 60)} min ago"
    if delta < 86400:
        return f"{int(delta // 3600)} h ago"
    if delta < 7 * 86400:
        return f"{int(delta // 86400)} d ago"
    return datetime.fromtimestamp(ts).strftime("%d %b %I:%M %p").lstrip("0")


def _group_label(ts: float) -> str:
    if not ts:
        return "Earlier"
    day = datetime.fromtimestamp(ts).date()
    today = datetime.now().date()
    if day == today:
        return "Today"
    if day == today - timedelta(days=1):
        return "Yesterday"
    if day >= today - timedelta(days=7):
        return datetime.fromtimestamp(ts).strftime("%A")
    return datetime.fromtimestamp(ts).strftime("%d %b %Y")


def _preview(text: str, width: int = 60) -> str:
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    body = " ".join(lines[:3])
    return body[:width] + ("…" if len(body) > width else "") if body else "(whitespace)"


def _human_size(n: int) -> str:
    size = float(n)
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            return f"{int(size)} {unit}" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024
    return f"{n} B"


def _stamp(ts: float) -> str:
    return datetime.fromtimestamp(ts).strftime("%d %b %Y, %I:%M %p").lstrip("0") if ts else "—"


class _Group(QWidget):
    """A 'Today' / 'Yesterday' heading."""

    def __init__(self, text: str, parent=None):
        super().__init__(parent)
        lay = QHBoxLayout(self); lay.setContentsMargins(12, 10, 12, 2)
        label = QLabel(text)
        label.setStyleSheet(f"color:{theme.HEADER};font-size:11px;font-weight:700;")
        lay.addWidget(label); lay.addStretch()


class _Entry(QWidget):
    """One clipboard entry.

    A copied picture gets a big card, so a screenshot can be picked out of a long
    history at a glance; text entries stay compact rows.
    """

    picked = Signal(object)        # copy it back (double-click)
    selected = Signal(object)      # show it in the preview
    removed = Signal(object)

    def __init__(self, item: ClipItem, parent=None):
        super().__init__(parent)
        self.item = item
        self._hover = False
        self._selected = False
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.picture = item.image if item.image and os.path.exists(item.image) else ""
        if self.picture:
            self._build_picture()
        else:
            self._build_row()
        for child in self.findChildren(QLabel):
            child.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

    # ---- a picture: a big card
    def _build_picture(self) -> None:
        lay = QVBoxLayout(self); lay.setContentsMargins(8, 8, 8, 8); lay.setSpacing(7)
        self.thumb = QLabel(); self.thumb.setFixedSize(IMAGE_W, IMAGE_H)
        self.thumb.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.thumb.setStyleSheet("background:rgba(255,255,255,0.05);border-radius:10px;")
        pm = _scaled_picture(self.picture, IMAGE_W, IMAGE_H)
        if not pm.isNull():
            self.thumb.setPixmap(pm)
        self.thumb.setToolTip(self.picture)
        lay.addWidget(self.thumb, 0, Qt.AlignmentFlag.AlignHCenter)

        row = QHBoxLayout(); row.setSpacing(8)
        text = QVBoxLayout(); text.setSpacing(1)
        first = (self.item.text or "").strip().splitlines()[0] if (self.item.text or "").strip() else ""
        title = QLabel(); title.setStyleSheet(f"color:{theme.TEXT};font-size:13px;font-weight:600;")
        title.setTextInteractionFlags(Qt.TextInteractionFlag.NoTextInteraction)
        title.setText(QFontMetrics(title.font()).elidedText(
            first or "Copied picture", Qt.TextElideMode.ElideRight, IMAGE_W - 90))
        sub = QLabel("Image"); sub.setStyleSheet(f"color:{theme.MUTED};font-size:11px;")
        text.addWidget(title); text.addWidget(sub)
        row.addLayout(text, 1)
        when = QLabel(datetime.fromtimestamp(self.item.at).strftime("%I:%M %p").lstrip("0") if self.item.at else "")
        when.setStyleSheet(f"color:{theme.HEADER};font-size:10px;")
        row.addWidget(when, 0, Qt.AlignmentFlag.AlignVCenter)
        self.remove_btn = QPushButton(); self.remove_btn.setObjectName("iconbtn")
        self.remove_btn.setIcon(icons.glyph("close", 12, theme.MUTED))
        self.remove_btn.setFixedSize(22, 22); self.remove_btn.setToolTip("Remove")
        self.remove_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.remove_btn.clicked.connect(lambda: self.removed.emit(self.item))
        row.addWidget(self.remove_btn, 0, Qt.AlignmentFlag.AlignVCenter)
        lay.addLayout(row)

    # ---- text: a compact row
    def _build_row(self) -> None:
        lay = QHBoxLayout(self); lay.setContentsMargins(10, 7, 8, 7); lay.setSpacing(10)
        self.thumb = QLabel(); self.thumb.setFixedSize(THUMB, THUMB)
        self.thumb.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.thumb.setStyleSheet("background:rgba(255,255,255,0.05);border-radius:8px;")
        self.thumb.setPixmap(icons.glyph("doc", 18, theme.MUTED))
        lay.addWidget(self.thumb)

        text = QVBoxLayout(); text.setSpacing(1)
        first = (self.item.text or "").strip().splitlines()[0] if (self.item.text or "").strip() else ""
        title = QLabel(); title.setStyleSheet(f"color:{theme.TEXT};font-size:13px;font-weight:600;")
        title.setTextInteractionFlags(Qt.TextInteractionFlag.NoTextInteraction)
        title.setText(QFontMetrics(title.font()).elidedText(
            first or "Clipboard", Qt.TextElideMode.ElideRight, 230))
        kind = "Image" if self.picture else "Text"
        if self.item.favorite:
            kind = "★ " + kind
        sub = QLabel(kind); sub.setStyleSheet(f"color:{theme.MUTED};font-size:11px;")
        text.addWidget(title); text.addWidget(sub)
        lay.addLayout(text, 1)

        when = QLabel(datetime.fromtimestamp(self.item.at).strftime("%I:%M %p").lstrip("0") if self.item.at else "")
        when.setStyleSheet(f"color:{theme.HEADER};font-size:10px;")
        lay.addWidget(when, 0, Qt.AlignmentFlag.AlignTop)
        self.remove_btn = QPushButton(); self.remove_btn.setObjectName("iconbtn")
        self.remove_btn.setIcon(icons.glyph("close", 12, theme.MUTED))
        self.remove_btn.setFixedSize(22, 22); self.remove_btn.setToolTip("Remove")
        self.remove_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.remove_btn.clicked.connect(lambda: self.removed.emit(self.item))
        lay.addWidget(self.remove_btn, 0, Qt.AlignmentFlag.AlignTop)

    def set_selected(self, on: bool) -> None:
        self._selected = on
        self.update()

    def enterEvent(self, e):
        self._hover = True; self.update(); super().enterEvent(e)

    def leaveEvent(self, e):
        self._hover = False; self.update(); super().leaveEvent(e)

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self.selected.emit(self.item)
        super().mouseReleaseEvent(e)

    def mouseDoubleClickEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self.picked.emit(self.item)

    def paintEvent(self, e):
        if self._selected or self._hover:
            p = QPainter(self)
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(theme.qcolor("SELECT", 200) if self._selected else theme.qcolor("TEXT", 12))
            p.drawRoundedRect(self.rect().adjusted(2, 0, -2, 0), 10, 10)
            p.end()
        super().paintEvent(e)


class _InfoRow(QWidget):
    def __init__(self, label: str, value: str, parent=None):
        super().__init__(parent)
        lay = QHBoxLayout(self); lay.setContentsMargins(0, 3, 0, 3); lay.setSpacing(12)
        name = QLabel(label); name.setFixedWidth(84)
        name.setStyleSheet(f"color:{theme.MUTED};font-size:12px;")
        val = QLabel(); val.setStyleSheet(f"color:{theme.TEXT};font-size:12px;")
        val.setText(QFontMetrics(val.font()).elidedText(value, Qt.TextElideMode.ElideMiddle, 340))
        val.setToolTip(value)
        lay.addWidget(name); lay.addWidget(val, 1)


class ClipboardPanel(QWidget):
    """The clipboard history window."""

    def __init__(self, history: ClipboardHistory, parent=None):
        super().__init__(None, Qt.WindowType.FramelessWindowHint)   # independent top-level window
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setMinimumWidth(WIDTH)
        self.setWindowTitle("Clipboard history — AI PC Assistant")
        self.setStyleSheet(theme.QSS)
        self.history = history
        self.animate = True
        self.on_copy: callable = None
        self._current: ClipItem | None = None
        self._entries: list[_Entry] = []
        self._kind = "All"
        self._build()
        self._reload()

    def _build(self):
        root = QVBoxLayout(self); root.setContentsMargins(0, 0, 0, 0); root.setSpacing(0)
        body = QWidget(self)
        root.addWidget(body)
        lay = QVBoxLayout(body); lay.setContentsMargins(14, 12, 14, 10); lay.setSpacing(10)

        # ---- header: the mark, the filter field and the trash button, like the reference
        head = QHBoxLayout(); head.setSpacing(10)
        self.field = QWidget(); self.field.setObjectName("searchwrap")
        box = QHBoxLayout(self.field); box.setContentsMargins(12, 0, 6, 0); box.setSpacing(9)
        logo = QLabel(); logo.setPixmap(icons.glyph("mark", 22, theme.ACCENT))
        sep = QFrame(); sep.setObjectName("searchsep"); sep.setFixedWidth(1); sep.setFixedHeight(22)
        self.search = QLineEdit(); self.search.setObjectName("searchbox")
        self.search.setPlaceholderText("Type to filter entries…")
        self.search.textChanged.connect(lambda _t: self._reload())
        self.search.setFixedHeight(34)
        self.clear_btn = QPushButton(); self.clear_btn.setObjectName("iconbtn")
        self.clear_btn.setIcon(icons.glyph("trash", 16, theme.MUTED)); self.clear_btn.setIconSize(QSize(16, 16))
        self.clear_btn.setFixedSize(30, 30)
        self.clear_btn.setToolTip("Clear the history")
        self.clear_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.clear_btn.clicked.connect(self._clear)
        box.addWidget(logo); box.addWidget(sep); box.addWidget(self.search, 1); box.addWidget(self.clear_btn)
        head.addWidget(self.field, 1)
        lay.addLayout(head)
        make_movable(self, [self.field], grip=True)   # drag by the header; the field itself still types

        # ---- type chips, above the history
        self._kind = "All"
        vbar = QHBoxLayout(); vbar.setSpacing(6)
        self.kind_btns = {}
        for name in ("All", "Text", "Image"):
            b = QPushButton(name); b.setCheckable(True)
            b.setChecked(name == "All")
            b.clicked.connect(lambda n=name: self._set_kind(n))
            self.kind_btns[name] = b
            vbar.addWidget(b)
        vbar.addStretch()
        lay.addLayout(vbar)

        # ---- the history itself
        self.list_holder = QWidget()
        self.list_lay = QVBoxLayout(self.list_holder)
        self.list_lay.setContentsMargins(0, 0, 4, 0); self.list_lay.setSpacing(4)
        self.area = QScrollArea()
        self.area.setWidget(self.list_holder)
        self.area.setWidgetResizable(True)
        self.area.setFrameShape(QFrame.Shape.NoFrame)
        self.area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.area.setStyleSheet(
            "QScrollArea{background:transparent;border:none;}"
            "QScrollArea>QWidget>QWidget{background:transparent;}"
            "QScrollBar:vertical{width:8px;background:transparent;margin:4px 2px;}"
            "QScrollBar::handle:vertical{background:rgba(255,255,255,0.16);border-radius:3px;min-height:30px;}"
            "QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical{height:0;}")
        lay.addWidget(self.area, 1)

        # ---- what the selected entry is
        self.info_box = QVBoxLayout(); self.info_box.setSpacing(0)
        lay.addLayout(self.info_box)

        # ---- footer
        foot = QHBoxLayout(); foot.setSpacing(10)
        self.foot_lay = foot
        title = QLabel("Clipboard History"); title.setObjectName("muted")
        foot.addWidget(title); foot.addStretch()
        self.status = QLabel(""); self.status.setObjectName("muted")
        foot.addWidget(self.status)
        for text, keys in (("Copy back", ("Enter",)), ("Actions", ("Ctrl", "K"))):
            label = QLabel(text); label.setObjectName("muted"); foot.addWidget(label)
            for k in keys:
                cap = QLabel(k); cap.setObjectName("key"); foot.addWidget(cap)
        lay.addLayout(foot)

    def _set_kind(self, name: str) -> None:
        self._kind = name
        for n, b in self.kind_btns.items():
            b.setChecked(n == name)
        self._reload()

    def paintEvent(self, _e):
        panel_paint(self, None, "solid", RADIUS)

    # ------------------------------------------------------------------ list
    def _reload(self):
        while self.list_lay.count():
            item = self.list_lay.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        self._entries = []
        entries = self.history.visible_search(self.search.text(), limit=150)
        if self._kind != "All":
            entries = [e for e in entries if e.kind.casefold() == self._kind.casefold()]
        last = None
        keep = None
        for e in entries:
            group = _group_label(e.at)
            if group != last:
                self.list_lay.addWidget(_Group(group)); last = group
            row = _Entry(e)
            row.selected.connect(self._select)
            row.picked.connect(self._pick)
            row.removed.connect(self._remove)
            self.list_lay.addWidget(row)
            self._entries.append(row)
            if self._current is not None and e.text == self._current.text and e.image == self._current.image:
                keep = e
        if not entries:
            empty = QLabel("Nothing copied yet" if not self.search.text() else "Nothing matches that")
            empty.setObjectName("muted")
            empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
            empty.setContentsMargins(0, 40, 0, 0)
            self.list_lay.addWidget(empty)
        self.list_lay.addStretch()
        self.status.setText(f"{len(entries)} entries")
        if keep is None and entries:
            keep = entries[0]
        self._select(keep)
        self._fit_height()

    def _fit_height(self) -> None:
        """The window is only as tall as the history needs."""
        self.list_lay.activate()
        content = self.list_holder.sizeHint().height()
        head = self.field.sizeHint().height()
        foot = self.foot_lay.sizeHint().height()
        info = self.info_box.sizeHint().height()
        margins = 12 + 10 + 10 * 3          # the top and bottom padding and the gaps
        height = max(220, min(content + head + foot + info + margins, MAX_H))
        self.resize(WIDTH, int(height))

    def _select(self, item: ClipItem | None):
        self._current = item
        for row in self._entries:
            row.set_selected(item is not None and row.item is item)
        self._show_preview(item)

    # ------------------------------------------------------------------ preview
    def _show_preview(self, item: ClipItem | None):
        """The information about the entry that is selected."""
        while self.info_box.count():
            it = self.info_box.takeAt(0)
            if it.widget():
                w = it.widget(); w.hide(); w.setParent(None); w.deleteLater()
        if item is None:
            return
        picture = item.image if item.image and os.path.exists(item.image) else ""
        rows: list[tuple[str, str]] = []
        if picture:
            raw = QPixmap(picture)
            rows.append(("Type", "Image"))
            if not raw.isNull():
                rows.append(("Dimensions", f"{raw.width()} × {raw.height()}"))
            try:
                st = os.stat(picture)
                rows.append(("Size", _human_size(st.st_size)))
                rows.append(("Modified", _stamp(st.st_mtime)))
            except OSError:
                pass
            rows.insert(min(len(rows), 4), ("Created", _stamp(item.at)))
            rows.append(("Path", picture))
        else:
            text = item.text or ""
            rows = [("Type", "Text"), ("Characters", f"{len(text):,}"),
                    ("Lines", str(len(text.splitlines()) or 1)), ("Created", _stamp(item.at))]
        for label, value in rows:
            self.info_box.addWidget(_InfoRow(label, value))

    # ------------------------------------------------------------------ actions
    def _pick(self, item: ClipItem):
        """Copy the entry back to the clipboard."""
        if item.image and not item.text and os.path.exists(item.image):
            pm = QPixmap(item.image)
            if not pm.isNull():
                QGuiApplication.clipboard().setPixmap(pm)
                self.status.setText("Picture copied back")
                return
            self.status.setText("That picture is no longer on disk")
            return
        QGuiApplication.clipboard().setText(item.text)
        if callable(self.on_copy):
            self.on_copy(item.text)
        self.status.setText("Copied back to the clipboard")

    def _remove(self, item: ClipItem):
        self.history.remove(item.text)
        if self._current is item:
            self._current = None
        self._reload()

    def _clear(self):
        self.history.clear()
        self._current = None
        self._reload()
        self.status.setText("Clipboard history cleared")

    def keyPressEvent(self, e):
        """Up/Down move through the entries, Enter copies the selected one back, Esc closes.
        F toggles favourite, D or Del removes the selected entry, Shift+Enter copies its plain text."""
        key = e.key()
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and (e.modifiers() & Qt.KeyboardModifier.ShiftModifier) and self._current is not None:
            item = self._current
            plain = item.text or item.image
            QGuiApplication.clipboard().setText(plain)
            if callable(self.on_copy):
                self.on_copy(plain)
            self.status.setText("Plain text copied back")
            return
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and self._current is not None:
            self._pick(self._current); return
        if key == Qt.Key.Key_F and self._current is not None:
            self.history.toggle_favorite(self._current.text)
            self._reload(); return
        if key in (Qt.Key.Key_D, Qt.Key.Key_Delete) and self._current is not None:
            self._remove(self._current); return
        if key in (Qt.Key.Key_Down, Qt.Key.Key_Up) and self._entries:
            items = [r.item for r in self._entries]
            idx = items.index(self._current) if self._current in items else -1
            idx = max(0, min(len(items) - 1, idx + (1 if key == Qt.Key.Key_Down else -1)))
            self._select(items[idx])
            self.area.ensureWidgetVisible(self._entries[idx])
            return
        if key == Qt.Key.Key_Escape:
            self.hide(); return
        super().keyPressEvent(e)

    def show_history(self, anchor: QRect | None = None) -> None:
        if self.isVisible():                     # already open: raise it where it is
            self.raise_(); self.activateWindow()
            self.search.setFocus(); self.search.selectAll()
            return
        scr = QGuiApplication.primaryScreen()
        avail = scr.availableGeometry()
        pos = quicklook_position(anchor or avail, self.size(), avail)
        slide_in(self, pos, self.animate, dy=8, duration=140)
        self.show(); self.raise_(); self.activateWindow()
        self.search.setFocus()
        self.search.selectAll()
