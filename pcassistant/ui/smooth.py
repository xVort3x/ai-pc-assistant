"""Smooth (eased) scrolling for the result list."""
from __future__ import annotations

import os
import time

from typing import Callable

from PySide6.QtCore import QEasingCurve, QMimeData, QObject, Qt, QTimer, QUrl, QVariantAnimation
from PySide6.QtGui import QDrag, QPainter, QPixmap
from PySide6.QtWidgets import QAbstractItemView, QListView, QScrollBar

from ..core.models import ActionType, Kind, Result
from . import motion

NOTCH_PX = 96          # pixels per mouse-wheel notch (~1.8 rows)
REVEAL_MS = 140        # first paint after a summon / mode switch: rows settle in
REVEAL_STAGGER = 0.015  # seconds between rows
REVEAL_CAP = 0.09      # don't let long lists take forever to finish


def _drag_thumb(path: str, size: int = 96) -> QPixmap | None:
    """The drag preview thumbnail: the file's own picture, scaled; None when there is none."""
    pm = QPixmap(path)
    if pm.isNull():
        return None
    return pm.scaled(size, size, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)


def _drag_mime(res) -> QMimeData:
    """Build the mime data for dragging a result out of the launcher."""
    md = QMimeData()
    target = (res.target or "").strip()
    if target.lower().startswith("shell:"):
        md.setText(target)
        md.setData("application/x-pcassistant-app", target.encode("utf-8"))
    elif target and (os.path.exists(target) or "\\" in target or "/" in target):
        md.setUrls([QUrl.fromLocalFile(target)])
        md.setText(os.path.basename(target) or target)
    else:
        md.setText(res.title or target)
    return md


def _drag_icon(res, size: int = 96) -> QPixmap:
    """A thumbnail for any result: the file/app/folder icon, never None."""
    out = QPixmap(size, size)
    out.fill(Qt.GlobalColor.transparent)
    try:
        from .widgets import app_icon_pixmap
        src = app_icon_pixmap(res, size)
        if src is not None and not src.isNull():
            p = QPainter(out)
            p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            scaled = src.scaled(size, size, Qt.AspectRatioMode.KeepAspectRatio,
                                Qt.TransformationMode.SmoothTransformation)
            p.drawPixmap((size - scaled.width()) // 2, (size - scaled.height()) // 2, scaled)
            p.end()
    except Exception:
        pass
    return out


class SmoothScroller(QObject):
    def __init__(self, bar: QScrollBar, duration: int = 210):
        super().__init__(bar)
        self.bar, self.duration, self.target = bar, duration, 0
        self.anim = QVariantAnimation(self)
        self.anim.setEasingCurve(QEasingCurve.Type.OutQuint)
        self.anim.valueChanged.connect(lambda v: self.bar.setValue(int(round(v))))

    def _base(self) -> float:
        return self.target if self.anim.state() == QVariantAnimation.State.Running else self.bar.value()

    def scroll_by(self, delta: float) -> None:
        self.scroll_to(self._base() + delta)

    def scroll_to(self, value: float) -> None:
        v = max(self.bar.minimum(), min(self.bar.maximum(), int(round(value))))
        self.target = v
        self.anim.stop()
        if v == self.bar.value():
            return
        # Duration grows with distance (bounded) so a long jump doesn't rush and
        # rapid wheel notches don't all take the same fixed time and stutter.
        distance = abs(v - self.bar.value())
        duration = motion.scroll_duration(distance)
        if duration <= 0:
            self.bar.setValue(v)             # reduced motion: land at once
            return
        self.anim.setDuration(duration)
        self.anim.setStartValue(self.bar.value()); self.anim.setEndValue(v)
        self.anim.start()

    def stop(self) -> None:
        self.anim.stop()
        self.target = self.bar.value()

    def wheel(self, event) -> None:
        px = event.pixelDelta().y()
        delta = -px if px else -event.angleDelta().y() / 120.0 * NOTCH_PX
        if delta:
            self.scroll_by(delta)
        event.accept()


class SmoothListView(QListView):
    """QListView with eased wheel/keyboard scrolling."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.scroller = SmoothScroller(self.verticalScrollBar())
        self.viewport().setAutoFillBackground(False)
        self.animate = True                         # off in synchronous tests / reduced motion
        self.row_hints: list[str] = []             # extra key caps for the highlighted row
        self._reveal_t0 = 0.0
        self._reveal_on = False
        self._reveal_timer = QTimer(self, interval=16)
        self._reveal_timer.timeout.connect(self._reveal_tick)
        self.open_result: Callable[[Result], None] | None = None   # wired to the launcher in main_window: opens the dropped file
        self._drag_press = None                                     # last press position, to start a drag past the threshold

    # ---- drag & drop: drag file results out of the window (Explorer / other apps)
    def mousePressEvent(self, e) -> None:
        super().mousePressEvent(e)
        self._drag_press = e.position().toPoint()

    def mouseMoveEvent(self, e) -> None:
        super().mouseMoveEvent(e)
        if not (e.buttons() & Qt.MouseButton.LeftButton):
            self._drag_press = None
            return
        if self._drag_press is None:
            self._drag_press = e.position().toPoint()
        if (e.position().toPoint() - self._drag_press).manhattanLength() < 6:
            return
        idx = self.indexAt(e.position().toPoint())
        if not idx.isValid():
            return
        res = self.model().result_at(idx.row())
        if res is None:
            return
        draggable = res.action in (ActionType.OPEN_PATH, ActionType.BROWSE, ActionType.LAUNCH) and bool(res.target)
        if not draggable:
            return
        md = _drag_mime(res)
        drag = QDrag(self)
        drag.setMimeData(md)
        thumb = _drag_thumb(res.target)
        if thumb is None:
            thumb = _drag_icon(res, 96)
        if thumb is not None and not thumb.isNull():
            drag.setPixmap(thumb)
            drag.setHotSpot(QPoint(thumb.width() // 2, thumb.height() // 2))
        drag.exec(Qt.DropAction.CopyAction, Qt.DropAction.CopyAction)
        self._drag_press = None

    def dragEnterEvent(self, e) -> None:
        if e.mimeData.hasUrls():
            e.acceptProposedAction()
        else:
            super().dragEnterEvent(e)

    def dropEvent(self, e) -> None:
        urls = e.mimeData.urls()
        if not urls or not self.open_result:
            return
        path = urls[0].toLocalFile()
        if not path:
            return
        res = Result(path=path and os.path.basename(path) or path, Kind=Kind.FILE,
                     action=ActionType.OPEN_PATH, target=path)
        self.open_result(res)

    # ---- staggered row entrance
    def setCompact(self, on: bool) -> None:
        """Switch between the tall rows and the short ones of the compact window."""
        delegate = self.itemDelegate()
        setter = getattr(delegate, "set_compact", None)
        if callable(setter):
            setter(bool(on))
            self.viewport().update()

    def row_height(self) -> int:
        """The height of one result row."""
        delegate = self.itemDelegate()
        getter = getattr(delegate, "row_height", None)
        return int(getter()) if callable(getter) else 52

    def rows_height(self) -> int:
        """The height every row needs, counting the tall ones (the calculator card)."""
        delegate = self.itemDelegate()
        measure = getattr(delegate, "height_of", None)
        if not callable(measure):
            return 0
        total = 0
        for row in self.model().rows:
            total += measure(row)
        return total

    def start_reveal(self) -> None:
        """Fade/slide rows in after a summon or mode change (not on every keystroke)."""
        if not self.animate or motion.ms(REVEAL_MS) <= 0 or not self.model() or self.model().rowCount() == 0:
            return
        self._reveal_t0 = time.monotonic()
        self._reveal_on = True
        self._reveal_timer.start()
        self.viewport().update()

    def reveal_for(self, row: int) -> float:
        """0..1 paint progress for a row, 1 when no entrance animation is running."""
        if not self._reveal_on:
            return 1.0
        return motion.reveal_progress(time.monotonic() - self._reveal_t0, row,
                                      duration_ms=REVEAL_MS, stagger_s=REVEAL_STAGGER,
                                      cap_s=REVEAL_CAP)

    def _reveal_tick(self) -> None:
        if not self._reveal_on:
            self._reveal_timer.stop(); return
        if time.monotonic() - self._reveal_t0 > REVEAL_CAP + REVEAL_MS / 1000.0:
            self._reveal_on = False
            self._reveal_timer.stop()
        self.viewport().update()

    # ---- scrolling
    def wheelEvent(self, e):
        self.scroller.wheel(e)

    def scrollContentsBy(self, dx, dy):
        super().scrollContentsBy(dx, dy)             # move the rows
        self.viewport().update()                     # repaint fully

    def scroll_to_index(self, index, margin: int = 12) -> None:
        if not index.isValid():
            return
        bar = self.verticalScrollBar()
        r = self.visualRect(index)
        top, bottom = r.top() + bar.value(), r.bottom() + bar.value()
        cur = self.scroller._base()
        if index.row() <= 1 and top <= 40:
            self.scroller.scroll_to(0)               # keep the first section header in view
        elif top - margin < cur:
            self.scroller.scroll_to(top - margin)
        elif bottom + margin > cur + self.viewport().height():
            self.scroller.scroll_to(bottom + margin - self.viewport().height())
