"""The launcher window."""
from __future__ import annotations

import logging
import os
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path

from PySide6.QtCore import (QEasingCurve, QEvent, QObject, QPoint, QRect, QSize, Qt, QTimer,
                            QVariantAnimation, Signal)
from PySide6.QtGui import QCursor, QDrag, QGuiApplication, QIcon, QTextCursor
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QFileDialog, QFrame, QGraphicsOpacityEffect,
                               QHBoxLayout, QInputDialog, QLabel,
                               QLineEdit, QMenu, QPushButton, QSizePolicy, QStackedWidget, QTextBrowser, QVBoxLayout,
                               QWidget)

from ..bootstrap import Services
from ..core import features, gtranslate
from ..core.actions import actions_for
from ..core.controller import Outcome, Status
from ..core.filetypes import FILE_TYPES, extension_of
from ..core.gemini import GeminiError
from ..core.lang import translation_request
from ..core.launch_policy import LaunchDecision
from ..core.models import ActionType, Kind, Mode, Result, SearchContext
from ..core import quicklook
from ..core import winsearch
from ..core.snippets import expand_tokens, find_exact, snippets_from
from ..core.shortcuts import AppShortcut, shortcuts_from
from ..core.textextract import extract_text
from . import anim, fonts, icons, theme
from .band_shell import BandShell
from .details_panel import DetailsPanel
from .details_pane import ResultDetailsPane
from .help_panel import HelpPanel
from .notes_panel import NotesPanel
from .quick_note import QuickNoteWindow
from .search_bubble import BubblePopup
from .preview_panel import PreviewPanel
from .actions_popup import ActionsPopup
from .clipboard_panel import ClipboardPanel
from .translate_panel import TranslatePanel
from .dialogs import ConfirmRunDialog, ShortcutDialog
from .glass import RADIUS
from .panel_anim import fade_in
from .placement import launcher_position, pick_screen
from .settings_dialog import SettingsDialog
from .smooth import SmoothListView, SmoothScroller
from .sounds import SoundPlayer
from .tabbutton import TabButton
from .widgets import (ResultDelegate, ResultModel, drag_mime, drag_pixmap, panel_paint, warm_generation,
                      warm_icons, warm_pending)

log = logging.getLogger(__name__)
TABS = [("Home", "home"), ("Desktop", "desktop"), ("Downloads", "download"), ("Documents", "doc"),
        ("Pictures", "image"), ("Music", "music"), ("Videos", "video")]
K = Qt.Key


class ResultListView(SmoothListView):
    """The results list, with drag-out: pull a file, folder or app row out of the launcher and drop it
    in Explorer or another app.  The drag carries the row's path (or an app's launch target) and its icon."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._drag_origin: QPoint | None = None      # where the left button went down, until a drag starts

    def mousePressEvent(self, e) -> None:
        left = e.button() == Qt.MouseButton.LeftButton
        self._drag_origin = e.position().toPoint() if left else None
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e) -> None:
        # Skip SmoothListView's own mouseMoveEvent: its older drag code cannot run (it uses QPoint without
        # importing it), and it would start a second drag.  This reaches the plain QListView handler.
        super(SmoothListView, self).mouseMoveEvent(e)
        if self._drag_origin is None or not (e.buttons() & Qt.MouseButton.LeftButton):
            self._drag_origin = None
            return
        if (e.position().toPoint() - self._drag_origin).manhattanLength() < QApplication.startDragDistance():
            return
        origin, self._drag_origin = self._drag_origin, None
        drag = self.build_drag(self.indexAt(origin))
        if drag is not None:
            self._exec_drag(drag)

    def build_drag(self, index) -> QDrag | None:
        """The drag for a row (its mime data and its icon), or None when the row cannot be dragged."""
        model = self.model()
        res = model.result_at(index.row()) if model is not None and index.isValid() else None
        mime = drag_mime(res)
        if mime is None:
            return None
        drag = QDrag(self)
        drag.setMimeData(mime)
        thumb = drag_pixmap(res)
        drag.setPixmap(thumb)
        size = thumb.deviceIndependentSize().toSize()
        drag.setHotSpot(QPoint(size.width() // 2, size.height() // 2))
        return drag

    def _exec_drag(self, drag: QDrag) -> None:
        # The release that ends a drag is swallowed by it, so the row is not also opened by a click.
        drag.exec(Qt.DropAction.CopyAction, Qt.DropAction.CopyAction)


class SearchBridge(QObject):
    """Runs searches off the UI thread; the generation id drops stale answers."""
    done = Signal(int, str, object)
    partial = Signal(int, str, object)     # results as plugins finish, not all at once

    def __init__(self, sync: bool = False):
        super().__init__()
        self._sync = sync
        self.latest = 0          # newest generation asked for: older queued searches are skipped
        self._pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="search")

    def submit(self, gen: int, query: str, fn) -> None:
        def run():
            try:
                if gen < self.latest:        # a newer keystroke already replaced this search
                    return
                res = fn()
            except Exception:
                log.exception("search failed")
                res = []
            self.done.emit(gen, query, res)
        run() if self._sync else self._pool.submit(run)

    def submit_streaming(self, gen: int, query: str, fn) -> None:
        """Run a search that reports its results as they arrive.

        The fast plugins (apps, commands) land on screen in a millisecond; a slow one
        (a file scan) fills in afterwards instead of holding
        everything back.
        """
        def partial(results):
            self.partial.emit(gen, query, results)

        def run():
            try:
                if gen < self.latest:
                    return
                res = fn(partial)
            except Exception:
                log.exception("search failed")
                res = []
            self.done.emit(gen, query, res)
        run() if self._sync else self._pool.submit(run)


class AIBridge(QObject):
    """Streams a Gemini answer on a worker thread; generation id drops answers to superseded questions."""
    chunk = Signal(int, str)
    done = Signal(int, str)          # error message, "" on success

    def __init__(self, sync: bool = False):
        super().__init__()
        self._sync = sync
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="ai")

    def submit(self, gen: int, client, question: str, mode: str = "ask") -> None:
        def run():
            err = ""
            try:
                for t in client.stream(question, mode):
                    self.chunk.emit(gen, t)
            except GeminiError as e:
                err = str(e)
            except Exception:
                log.exception("ask failed"); err = "Something went wrong asking Gemini."
            self.done.emit(gen, err)
        run() if self._sync else self._pool.submit(run)


class TranslateBridge(QObject):
    """Runs one Google Translate request off the UI thread; the generation id drops stale answers."""
    done = Signal(int, str, str)         # generation, translated text, detected source code
    failed = Signal(int, str)            # generation, the reason it could not be translated

    def __init__(self, sync: bool = False):
        super().__init__()
        self._sync = sync
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="translate")

    def submit(self, gen: int, text: str, source: str, target: str, key: str = "") -> None:
        def run():
            try:
                translated, detected = gtranslate.translate(text, target, source, key)
            except gtranslate.TranslateError as e:
                self.failed.emit(gen, str(e)); return
            except Exception:
                log.exception("translate failed")
                self.failed.emit(gen, "The translator could not reach Google Translate.")
                return
            self.done.emit(gen, translated, detected)
        run() if self._sync else self._pool.submit(run)


class ChecksumBridge(QObject):
    """Hashes one file on a worker thread: a 4 GB disk image must not freeze the launcher."""
    done = Signal(str, str)                 # path, digest ("" when it could not be read)

    def __init__(self, sync: bool = False):
        super().__init__()
        self._sync = sync
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="checksum")

    def submit(self, path: str) -> None:
        def run():
            try:
                from ..core.filedit import checksum
                digest = checksum(path)
            except (OSError, ValueError):
                digest = ""
            self.done.emit(path, digest)
        run() if self._sync else self._pool.submit(run)


def _key(text: str) -> QLabel:
    l = QLabel(); l.setObjectName("key")
    if text in ("⏎", "Enter"):
        l.setText("Enter")
        l.setToolTip("Open (Enter)")
    else:
        l.setText(text)
    l.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
    l.setAlignment(Qt.AlignmentFlag.AlignCenter)
    return l


def _hint(text: str) -> QLabel:
    l = QLabel(text); l.setObjectName("muted")
    l.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
    l.setAlignment(Qt.AlignmentFlag.AlignVCenter)
    return l


class LauncherWindow(QWidget):
    WIDTH, LIST_H = 820, 430
    COMPACT_W = 600                  # the small floating window from the reference
    COMPACT_LIST_MAX = 760           # ceiling; the screen can lower it further
    COMPACT_LIST_MIN = 120           # enough for the search-bar-less result area
    ANSWER_H = 400                   # the quick-AI answer gets reading room, not a sliver
    timer_fired = Signal(str)

    def __init__(self, services: Services, tab_roots: dict[str, str] | None = None, *,
                 auto_hide: bool = True, sync: bool = False, on_settings_saved=None,
                 on_shortcuts_changed=None):
        super().__init__(None, Qt.WindowType.FramelessWindowHint | Qt.WindowType.Tool
                         | Qt.WindowType.WindowStaysOnTopHint)
        self.s = services
        fonts.ensure_registered()
        self.setWindowIcon(icons.app_icon())
        self.auto_hide = auto_hide
        self._quick_ai = False
        self._reveal_pending = False
        self._sounds = SoundPlayer(enabled=not sync and services.settings.value.sounds_enabled)
        self._last_thump = 0.0                      # when the last keystroke thump played (held keys are rate-limited)
        home = os.path.expanduser("~")
        self.tab_roots = tab_roots or {n: (home if n == "Home" else os.path.join(home, n)) for n, _ in TABS}
        self.mode, self.tab, self.cur_dir = Mode.APPS, "Home", self.tab_roots["Home"]
        self._gen, self._modal_open = 0, False
        self._type_filter: Kind | None = None     # the "All Types" filter
        self._file_type: str | None = None        # a file type from the same menu ("PDF", "Images", ...)
        self.on_settings_saved = on_settings_saved or (lambda _s: None)
        self.on_shortcuts_changed = on_shortcuts_changed or (lambda: None)
        self._ai_gen, self._answer_text, self._answer_done, self._answer_err = 0, "", False, ""
        self._ai_mode = "ask"
        self._translate_gen = 0          # newer keystrokes drop translations of older text
        self._translate_target = ""      # the language the fallback is translating into
        self._translate_source = ""      # the language it was told the text is written in
        self._translate_bridge = TranslateBridge(sync)
        self._translate_bridge.done.connect(self._translate_done)
        self._translate_bridge.failed.connect(self._translate_failed)
        self._checksum_bridge = ChecksumBridge(sync)
        self._checksum_bridge.done.connect(self._checksum_done)
        self._last_trash = None          # the last deleted item, so Ctrl+Z can bring it back
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setStyleSheet(theme.QSS)
        self.setAcceptDrops(True)                   # drop a file on the band/window to open it
        # The compact window is the default: a small floating panel, like the reference.
        self._compact = bool(getattr(services.settings.value, "compact_mode", True))
        self.setFixedWidth(self.COMPACT_W if self._compact else self.WIDTH)

        self.model = ResultModel()
        self.bridge = SearchBridge(sync)
        self.bridge.done.connect(self._apply)
        self.bridge.partial.connect(self._apply_partial)
        self.ai = AIBridge(sync)
        self.ai.chunk.connect(self._ai_chunk); self.ai.done.connect(self._ai_done)
        self.details = DetailsPanel(); self.preview = PreviewPanel()
        self.bubble = BubblePopup()                 # the Windows Search flyout card
        self.bubble.opened.connect(self._open_indexed)
        self.details.on_action = self._details_action
        self.details_pane = ResultDetailsPane(self)
        self.details_pane.on_action = self._pane_action
        self.preview.on_open = lambda: self._activate()
        self.preview.on_close = self._close_preview
        self.preview.on_copy_path = lambda: self._run_action("copy_path")
        self.translate = TranslatePanel()
        self.translate.on_copy = self._copy_to_clipboard
        self.translate.on_translate = self._translate_run
        self.translate.on_ask_gemini = self._translate_with_gemini
        self.clipboard_panel = ClipboardPanel(services.clipboard) if getattr(services, "clipboard", None) else None
        if self.clipboard_panel is not None:
            self.clipboard_panel.on_copy = self._copy_to_clipboard
        self.help = HelpPanel(); self.help.on_close = self._close_help
        # Made on first use: a keypad costs nothing to build, but nothing at startup either.
        self.calculator_panel = None
        self.notes = NotesPanel(services.notes, services.settings) if getattr(services, "notes", None) else None
        if self.notes is not None:
            self.notes.on_copy = self._copy_to_clipboard
            self.notes.animate = not sync
        self.quick_note_win = QuickNoteWindow(services.notes) if getattr(services, "notes", None) else None
        if self.quick_note_win is not None:
            self.quick_note_win.on_open_in_notes = self.open_notes
        self._details_on, self._preview_on = False, False
        self._was_active = False                   # had the focus (so it may hide itself)
        self._ql_path = ""                          # file currently shown by the QuickLook app
        self._ql_pending = ""                       # file waiting for QuickLook to start
        self._ql_mode = ""                          # "wait_app" | "place" | ""
        self._ql_deadline = 0.0
        self._ql_timer = QTimer(self, interval=200)
        self._ql_timer.timeout.connect(self._ql_poll)
        # While icons are still being read in the background, repaint so the real logos
        # appear as soon as they land.  The generation catches the final batch, whose
        # completion can race the last timer tick.
        self._warm_gen = warm_generation()
        self._warm_timer = QTimer(self, interval=220)
        self._warm_timer.timeout.connect(self._warm_tick)
        self._warm_timer.start()
        self.s.controller.clipboard = self._copy_to_clipboard
        self.s.controller.confirm = self._confirm
        # Clipboard history capture is debounced: Windows fires dataChanged a few times per copy.
        self._clip_timer = QTimer(self, singleShot=True, interval=220)
        self._clip_timer.timeout.connect(self._capture_clipboard)
        QGuiApplication.clipboard().dataChanged.connect(self._clip_timer.start)
        self.timer_fired.connect(self._on_timer_fired)
        if getattr(self.s, "timers", None) is not None:
            self.s.timers.on_fire = self.timer_fired.emit

        self._build()
        # opening/closing motion (off in the synchronous test mode, or when reduced motion is on)
        self._animate = not sync and services.settings.value.animations_enabled
        self.list.animate = self._animate
        self.preview.animate = self._animate
        self.details.animate = self._animate
        for b in self.tab_btns.values():
            b.animate = self._animate
        self._closing = False
        self._full_geo = QRect()
        self._radius = float(RADIUS)
        self._content_fx = None
        self._intro_anim = QVariantAnimation(self)
        self._intro_anim.setStartValue(0.0); self._intro_anim.setEndValue(1.0)
        self._intro_anim.setDuration(anim.INTRO_MS)
        self._intro_anim.valueChanged.connect(self._apply_intro)
        self._intro_anim.finished.connect(self._finish_intro)
        self._outro_anim = QVariantAnimation(self)
        self._outro_anim.setStartValue(0.0); self._outro_anim.setEndValue(1.0)
        self._outro_anim.setDuration(anim.OUTRO_MS)
        self._outro_anim.valueChanged.connect(self._apply_outro)
        self._outro_anim.finished.connect(self._outro_done)
        self.debounce = QTimer(self, singleShot=True, interval=0); self.debounce.timeout.connect(self._refresh)
        # A query the local plugins could not answer is retried against the Windows Search index;
        # that costs a PowerShell round trip, so it is debounced and never runs per keystroke.
        self.ws_bridge = SearchBridge(sync)
        self.ws_bridge.done.connect(self._indexed_hits)
        self.ws_timer = QTimer(self, singleShot=True, interval=320)
        self.ws_timer.timeout.connect(self._query_index)
        self._ws_gen, self._ws_text = 0, ""
        self._bubble_text = ""                      # the query the open card belongs to
        self.toast_timer = QTimer(self, singleShot=True); self.toast_timer.timeout.connect(self._fade_toast_out)
        self._toast_target, self._toast_start = QPoint(), QPoint()
        self._toast_fading = False
        self._toast_fx = QGraphicsOpacityEffect(self.toast)
        self._toast_fx.setOpacity(1.0)
        self.toast.setGraphicsEffect(self._toast_fx)
        self._toast_anim = QVariantAnimation(self)
        self._toast_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._toast_anim.valueChanged.connect(self._apply_toast)
        self._toast_anim.finished.connect(self._toast_finished)
        self.edit.textChanged.connect(self._on_text)
        self._set_mode(Mode.APPS, refresh=False)
        self._refresh()

    # ------------------------------------------------------------------ layout
    def _build(self):
        outer = QVBoxLayout(self); outer.setContentsMargins(0, 0, 0, 0); outer.setSpacing(0)
        self.content = QWidget(self)                       # fades as one piece during the intro/outro
        outer.addWidget(self.content)
        root = QHBoxLayout(self.content); root.setContentsMargins(0, 0, 0, 0); root.setSpacing(0)

        main = QWidget(); main.setObjectName("mainpanel")
        ml = QVBoxLayout(main); ml.setContentsMargins(0, 0, 0, 0); ml.setSpacing(0)
        self._main_lay = ml
        root.addWidget(main, 1)

        # One continuous band: the shell owns the search strip; the gear sits beside it.
        bar = QHBoxLayout(); bar.setContentsMargins(12, 12, 12, 12); bar.setSpacing(8)
        self.search_wrap = BandShell(self)
        # Alias the shell's children so every existing handler/test keeps working.
        self.search_icon = self.search_wrap.mark
        self.search_sep = self.search_wrap.sep
        self.chip = self.search_wrap.chip
        self.ai_chip = self.search_wrap.ai_chip
        self.edit = self.search_wrap.edit
        self.hint = self.search_wrap.hint
        self.clear_btn = self.search_wrap.clear_btn
        self.type_btn = self.search_wrap.type_btn
        self.mode_btn = self.search_wrap.mode_btn
        self.quick_ai = self.search_wrap.quick_ai
        self.edit.installEventFilter(self)
        self.chip.setCursor(Qt.CursorShape.PointingHandCursor)
        self.chip.clicked.connect(lambda: self._set_mode(Mode.APPS))
        self.ai_chip.setCursor(Qt.CursorShape.PointingHandCursor)
        self.ai_chip.clicked.connect(lambda: self._exit_quick_ai())
        self.clear_btn.setToolTip("Clear the search")
        self.clear_btn.clicked.connect(self._clear_search)
        self.mode_btn.setToolTip("Browse files"); self.mode_btn.clicked.connect(self._toggle_files)
        self.type_btn.clicked.connect(self._open_type_menu)
        self.type_btn.setToolTip("Only show these kinds of result")
        self.quick_ai.setToolTip("Press Tab to ask Gemini")

        self.gear_btn = QPushButton(); self.gear_btn.setObjectName("iconbtn")
        self.gear_btn.setIcon(self._qicon("gear", theme.MUTED, 18)); self.gear_btn.setIconSize(QSize(18, 18))
        self.gear_btn.setFixedSize(32, 32)
        self.gear_btn.setCursor(Qt.CursorShape.PointingHandCursor); self.gear_btn.setToolTip("Menu")
        self.gear_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus); self.gear_btn.clicked.connect(self._open_gear_menu)

        bar.addWidget(self.search_wrap, 1)
        bar.addWidget(self.gear_btn, 0, Qt.AlignmentFlag.AlignVCenter)
        ml.addLayout(bar)

        # A hairline accent under the search bar that fades in when the field has focus.
        self.focus_line = QFrame(); self.focus_line.setFixedHeight(2)
        theme.set_style(self.focus_line,
            "background:qlineargradient(x1:0,y1:0,x2:1,y2:0,"
            "stop:0 rgba(232,232,232,0), stop:0.5 rgba(232,232,232,190), stop:1 rgba(232,232,232,0));"
            "border-radius:1px;")
        self._focus_fx = QGraphicsOpacityEffect(self.focus_line)
        self._focus_fx.setOpacity(0.0)
        self.focus_line.setGraphicsEffect(self._focus_fx)
        self._focus_anim = QVariantAnimation(self)
        self._focus_anim.setDuration(190)
        self._focus_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._focus_anim.valueChanged.connect(lambda v: self._focus_fx.setOpacity(max(0.0, min(1.0, float(v)))))
        ml.addWidget(self.focus_line)

        self.tabs_wrap = QWidget(); tl = QHBoxLayout(self.tabs_wrap); tl.setContentsMargins(18, 0, 16, 10); tl.setSpacing(4)
        self.tab_btns: dict[str, QPushButton] = {}
        for name, glyph in TABS:
            b = TabButton(name); b.setObjectName("tab"); b.setIcon(self._qicon(glyph, theme.MUTED)); b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            b.setFixedHeight(28)
            b.animate = getattr(self, "_animate", False)
            b.setCursor(Qt.CursorShape.PointingHandCursor); b.clicked.connect(lambda _=False, n=name: self._select_tab(n))
            self.tab_btns[name] = b; tl.addWidget(b)
        tl.addStretch(); ml.addWidget(self.tabs_wrap)

        self.crumb_wrap = QWidget(); cl = QHBoxLayout(self.crumb_wrap); cl.setContentsMargins(18, 0, 18, 10); cl.setSpacing(8)
        self.back_btn = QPushButton(); self.back_btn.setObjectName("iconbtn"); self.back_btn.setIcon(self._qicon("chevron_left", theme.MUTED))
        self.back_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus); self.back_btn.clicked.connect(self._go_up)
        fi = QLabel(); fi.setPixmap(icons.glyph("folder", 16, theme.ACCENT)); self.crumb = QLabel(); self.crumb.setObjectName("path")
        cl.addWidget(self.back_btn); cl.addWidget(fi); cl.addWidget(self.crumb, 1); ml.addWidget(self.crumb_wrap)

        self.sep1 = self._sep(); ml.addWidget(self.sep1)

        self.list = ResultListView(); self.list.setModel(self.model); self.list.setItemDelegate(ResultDelegate(self.list))
        self.list.open_result = self._open_dropped  # a file dropped on the list opens like Enter would
        self.list.setMouseTracking(True); self.list.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.list.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.list.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.list.clicked.connect(lambda _i: self._activate())
        self.list.selectionModel().currentChanged.connect(lambda *_: self._on_selection())

        self.answer_page = QWidget(); al = QVBoxLayout(self.answer_page); al.setContentsMargins(22, 14, 18, 8); al.setSpacing(6)
        self.answer_head = QLabel(""); self.answer_head.setObjectName("muted"); self.answer_head.setWordWrap(True)
        self.answer = QTextBrowser(); self.answer.setOpenExternalLinks(True); self.answer.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.answer.setStyleSheet("QTextBrowser{font-size:15px;}")
        self.answer_scroll = SmoothScroller(self.answer.verticalScrollBar())
        # The answer page keeps its own hint line, now that the launcher has no footer.
        self.answer_hints = QHBoxLayout(); self.answer_hints.setSpacing(9)
        al.addLayout(self.answer_hints)
        al.addWidget(self.answer_head); al.addWidget(self.answer, 1)

        self.stack = QStackedWidget(); self.stack.setFixedHeight(self.LIST_H)
        self.stack.addWidget(self.list); self.stack.addWidget(self.answer_page)

        self.details_pane.setFixedHeight(self.LIST_H)
        body = QHBoxLayout(); body.setContentsMargins(0, 0, 0, 0); body.setSpacing(0)
        body.addWidget(self.stack, 1); body.addWidget(self._vsep()); body.addWidget(self.details_pane)
        self.body_row = body
        ml.addLayout(body)
        self.sep2 = self._sep(); ml.addWidget(self.sep2)
        ml.addStretch(1)                          # the panel is only as tall as its content

        # Raycast band look: the strip and the results are one continuous surface.
        # The old chrome rows stay alive (handlers/tests reference them) but are hidden.
        for chrome in (self.focus_line, self.tabs_wrap, self.crumb_wrap, self.sep1, self.sep2):
            chrome.hide()
        self.popup = ActionsPopup(self)
        self.toast = QLabel("", self); self.toast.setObjectName("toast"); self.toast.hide(); self.toast.setWordWrap(True)
        self._apply_compact()

    def _sync_placeholder(self) -> None:
        """The band shows the reference text in Apps mode; other modes keep their cues."""
        if self._quick_ai:
            return                                   # the AI path sets its own text
        if self.mode is Mode.FILES:
            self.edit.setPlaceholderText(self.cur_dir or "Type to search…")
        elif getattr(self, "_clipboard_mode", False):
            self.edit.setPlaceholderText("Search clipboard history…")
        else:
            self.edit.setPlaceholderText("Search for apps or commands…")

    def _clear_search(self) -> None:
        """Empty the search field and go back to the results (or the idle state)."""
        self.edit.clear()
        self._on_text("")
        self.edit.setFocus()

    def _sync_clear_button(self) -> None:
        """The clear button only shows when there is something to clear."""
        self.clear_btn.setVisible(bool(self.edit.text()) and not self._quick_ai)

    def _gear_menu(self) -> QMenu:
        """The gear menu: settings, the type filter, reindexing and the cheat sheet."""
        menu = QMenu(self)
        menu.setStyleSheet(theme.QSS)
        settings = menu.addAction("Settings…")
        settings.setShortcut("Ctrl+,")
        settings.triggered.connect(self.open_settings)
        types = menu.addAction("All Types…")
        types.setShortcut("Ctrl+Shift+T")
        types.triggered.connect(self._open_type_menu)
        # Folder jumps used to live in the visible tabs row; the band folded that
        # row away, so the same jumps are offered here.
        folders = menu.addMenu("Folders")
        for name, _glyph in TABS:
            a = folders.addAction(name)
            a.triggered.connect(lambda _c=False, n=name: (self._set_mode(Mode.FILES, refresh=False), self._select_tab(n)))
        layout = menu.addAction("Use the full window" if self._compact else "Use the compact window")
        layout.setShortcut("Ctrl+Shift+M")
        layout.triggered.connect(self.toggle_compact)
        menu.addSeparator()
        reindex = menu.addAction("Reindex apps && files")
        reindex.setShortcut("Ctrl+R")
        reindex.triggered.connect(self._reindex)
        help_a = menu.addAction("Keyboard shortcuts && tips")
        help_a.setShortcut("F1")
        help_a.triggered.connect(self._help)
        return menu

    def _open_gear_menu(self) -> None:
        self._gear_menu().exec(self.gear_btn.mapToGlobal(QPoint(self.gear_btn.width() - 12, self.gear_btn.height())))

    def _current_screen(self):
        """The monitor the launcher belongs to: its own, its home rect, or the pointer's."""
        if self.isVisible():
            screen = QGuiApplication.screenAt(self.geometry().center())
            if screen is not None:
                return screen
        home = getattr(self, "_full_geo", QRect())
        if home.isValid():
            screen = QGuiApplication.screenAt(home.center())
            if screen is not None:
                return screen
        return QGuiApplication.screenAt(QCursor.pos()) or QGuiApplication.primaryScreen()

    def _chrome_height(self) -> int:
        """Everything above and below the result list: search field, margins and gaps."""
        chrome = self.height() - self.stack.height()
        if self.isVisible() and chrome > 0:
            return chrome
        return 79 if self._compact else chrome

    def _fit_window(self) -> None:
        """Resize the window to its content, whatever the layout has cached.

        Hiding the Files tabs makes Qt grow the window's *minimum* height and it never
        shrinks it again on its own; the nested layouts also keep a stale size hint
        until they are activated again.  Recomputing them releases both.
        """
        intro = getattr(self, "_intro_anim", None)
        outro = getattr(self, "_outro_anim", None)
        if (intro is not None and intro.state() == QVariantAnimation.State.Running) \
                or (outro is not None and outro.state() == QVariantAnimation.State.Running):
            return                                   # the animation owns the size right now
        for _ in range(2):
            self.setMinimumHeight(0)
            for layout in (self.content.layout(), self._main_lay):
                layout.invalidate()
                layout.activate()
        screen = self._current_screen()
        avail = screen.availableGeometry() if screen is not None else None

        if self._compact:
            # adjustSize() adds the window frame, which this frameless panel does not
            # have: the content's own height is the one we want.
            height = max(0, self.content.sizeHint().height())
            if avail is not None:
                height = min(height, max(120, avail.height() - 16))
            self.resize(self.width(), height)
        else:
            self.adjustSize()
        if avail is not None and (self.isVisible() or getattr(self, "_full_geo", QRect()).isValid()):
            self._clamp_to_screen(avail)

    def _clamp_to_screen(self, avail: QRect) -> None:
        """Move the panel back inside the screen after it grows, keeping its home top-left."""
        home = getattr(self, "_full_geo", QRect())
        if not home.isValid():
            home = self.geometry()
        x = max(avail.left() + 8, min(home.x(), avail.right() - 7 - self.width()))
        y = max(avail.top() + 8, min(home.y(), avail.bottom() - 7 - self.height()))
        if (x, y) != (self.x(), self.y()):
            self.move(x, y)

    def _list_room(self) -> int:
        """How much height the compact list may use before it would leave the screen."""
        screen = self._current_screen()
        if screen is None:
            return self.COMPACT_LIST_MAX
        avail = screen.availableGeometry()
        home = getattr(self, "_full_geo", QRect())
        if home.isValid():
            top = home.top()
        elif self.isVisible():
            top = self.y()
        else:
            top = avail.top() + int(avail.height() * 0.16)
        room = avail.bottom() + 1 - 8 - top - self._chrome_height()
        return max(self.COMPACT_LIST_MIN, room)

    def _snapped_rows_height(self, cap: int) -> int:
        """The height of the whole rows that fit inside ``cap``, never half a row.

        The list reserves 8 px of padding below its rows, so the usable content area is
        ``cap - 8``.  At least the first result always shows, even when it alone is taller
        than the space left on the screen.
        """
        measure = getattr(self.list.itemDelegate(), "height_of", None)
        if not callable(measure):
            return max(0, min(cap - 8, self.list.rows_height()))
        usable = max(0, cap - 8)
        used = 0
        for row in self.model.rows:
            row_h = int(measure(row))
            if used + row_h > usable:
                break
            used += row_h
        if used <= 0 and self.model.rows:
            used = int(measure(self.model.rows[0]))   # always show the first result
        return used

    def _fit_list(self):
        """The list is only as tall as the results need: the window follows the content."""
        if self.stack.currentIndex() == 1:
            # An answer needs room to be read; the full layout already has the column.
            self.stack.setFixedHeight(self.ANSWER_H if self._compact else self.LIST_H)
            self.stack.setVisible(True)
            return
        if not self._compact:
            self.list.setViewportMargins(0, 0, 0, 0)
            self.stack.setFixedHeight(self.LIST_H)
            self.stack.setVisible(True)
            return
        rows = self.model.rows
        if not rows:
            # Nothing to show: the window is then just the search bar.  The stack is
            # hidden, not just flattened, so the layout leaves it out of its hint.
            self.stack.setFixedHeight(0)
            self.stack.setVisible(False)
            return
        # The rows are not all the same height (the calculator card is taller), so the
        # list is measured row by row.  Grow to the full content whenever the screen has
        # room; only scroll when it does not, and then stop on a row boundary.
        full = self.list.rows_height()
        cap = max(self.COMPACT_LIST_MIN, min(self.COMPACT_LIST_MAX, self._list_room()))
        content = full if full + 8 <= cap else self._snapped_rows_height(cap)
        height = max(self.COMPACT_LIST_MIN, content + 8)
        # The padding below the rows lives *outside* the viewport: if it were painted, the
        # top few pixels of the next row would peek through and look like a clipped row.
        self.list.setViewportMargins(0, 0, 0, max(8, height - content))
        self.stack.setFixedHeight(height)
        self.stack.setVisible(True)

    # ------------------------------------------------------------------ compact mode
    def _apply_compact(self):
        """The small floating window: no inline column, no footer, rows that fit."""
        compact = self._compact
        self.details_pane.setVisible(not compact)
        self.sep2.hide()                 # the band is one surface; no rule below it
        # The field keeps the mark, the hotkey caps, the type filter and the Files
        # toggle; the gear sits outside it, as in the reference.
        self.body_row.itemAt(1).widget().setVisible(not compact)      # the vertical rule
        self.list.setCompact(compact)
        self.setFixedWidth(self.COMPACT_W if compact else self.WIDTH)
        if not compact:
            self.stack.setFixedHeight(self.LIST_H)
            self.details_pane.setFixedHeight(self.LIST_H)
        else:
            self._fit_list()
        self._fit_window()

    def toggle_compact(self, save: bool = True):
        """Switch between the small floating window and the full layout."""
        self._compact = not self._compact
        self._apply_compact()
        if save:
            try:
                from dataclasses import replace as _replace
                self.s.settings.update(_replace(self.s.settings.value, compact_mode=self._compact))
            except Exception:
                log.debug("couldn't save the compact mode", exc_info=True)
        self._fit_list()
        self._fit_window()
        if self._full_geo.isValid():
            self.move(self._full_geo.topLeft())
            self.resize(self._full_geo.size())
        self._refresh()

    def _sep(self) -> QFrame:
        f = QFrame(); f.setObjectName("sep"); f.setFixedHeight(1); return f

    def _vsep(self) -> QFrame:
        f = QFrame(); f.setObjectName("vsep"); f.setFixedWidth(1); return f

    @staticmethod
    def _qicon(name: str, color: str, size: int = 18):
        from PySide6.QtGui import QIcon
        return QIcon(icons.glyph(name, size, color))

    def paintEvent(self, _e):
        running = (self._intro_anim.state() == QVariantAnimation.State.Running
                   or self._outro_anim.state() == QVariantAnimation.State.Running)
        panel_paint(self, None, "solid", self._radius if running else RADIUS)

    # ------------------------------------------------------------------ drag & drop
    def dragEnterEvent(self, e) -> None:
        if e.source() is self.list:                      # a row dragged out of this list: letting go in here
            e.ignore()                                   # must not open it
        elif e.mimeData().hasUrls():
            e.acceptProposedAction()
        else:
            super().dragEnterEvent(e)

    def dropEvent(self, e) -> None:
        if e.source() is self.list:
            return
        urls = e.mimeData().urls()
        if not urls:
            return
        path = urls[0].toLocalFile()
        if path:
            self._open_dropped(Result(os.path.basename(path) or path, Kind.FILE, ActionType.OPEN_PATH, path))
            e.acceptProposedAction()

    def _open_dropped(self, r: Result) -> None:
        """Open a dropped file through the same policy path as Enter."""
        out = self.s.controller.activate(r)
        self._handle(out, r)

    # ------------------------------------------------------------------ modes
    def _set_mode(self, mode: Mode, refresh: bool = True):
        if self._intro_anim.state() == QVariantAnimation.State.Running:
            self._finish_intro()                       # a mode change resizes the panel; stop mid-intro first
        self.mode = mode
        self._quick_ai = False; self.ai_chip.hide()
        self.preview.hide(); self._preview_on = False
        files = mode is Mode.FILES
        if files:
            self.chip.show(); fade_in(self.chip, getattr(self, "_animate", False), 140)
        else:
            self.chip.hide()
        self.search_icon.setVisible(not files)
        # Band look: tabs/crumbs are gone from the strip; folder jumps live in the
        # gear menu and the current path stays in the field.
        self.tabs_wrap.hide()
        self.crumb_wrap.hide()
        self._sync_placeholder()
        self.mode_btn.setIcon(self._qicon("folder", theme.ACCENT if files else theme.MUTED, 22))
        self._sync_search_icon()
        if files:
            self._select_tab(self.tab, refresh=False)
        self.edit.clear(); self.hint.hide()
        # Hiding the tabs/crumb makes Qt grow the window's *minimum* height, and it
        # never shrinks it again on its own — so the panel would stay tall and the
        # footer would stretch to fill the gap.
        self._fit_window()
        self._reveal_pending = True
        if refresh:
            self._refresh()
        self.list.start_reveal()
        self.edit.setFocus()

    def _toggle_files(self):
        self._set_mode(Mode.APPS if self.mode is Mode.FILES else Mode.FILES)

    # ---- Quick AI (Tab, like Raycast)
    def _enter_quick_ai(self):
        if self.mode is not Mode.APPS:
            self._set_mode(Mode.APPS, refresh=False)
        self._quick_ai = True
        self.ai_chip.show(); fade_in(self.ai_chip, getattr(self, "_animate", False), 140)
        self.chip.hide(); self.search_icon.hide()
        self._sync_search_icon()
        self.edit.setPlaceholderText("Ask Gemini anything…")
        self.edit.clear(); self.edit.setFocus()
        self._refresh()

    def _exit_quick_ai(self):
        if not self._quick_ai:
            return
        self._quick_ai = False
        self.ai_chip.hide(); self.search_icon.show()
        self._sync_search_icon()
        self._sync_placeholder()
        self.edit.clear(); self.edit.setFocus()
        self._refresh()

    def _select_tab(self, name: str, refresh: bool = True):
        self.tab = name
        self.cur_dir = self.tab_roots.get(name, self.tab_roots["Home"])
        for n, b in self.tab_btns.items():
            b.setProperty("active", "true" if n == name else "false"); b.style().unpolish(b); b.style().polish(b)
            b.set_active(n == name)
            b.setIcon(self._qicon(dict(TABS)[n], theme.TEXT if n == name else theme.MUTED))
        self.crumb.setText(self.cur_dir)
        self._sync_placeholder()
        if refresh:
            self.edit.clear(); self._refresh()

    def _browse(self, path: str):
        self.cur_dir = path; self.crumb.setText(path); self.edit.clear()
        self._sync_placeholder()
        self._refresh()

    def _go_up(self):
        parent = os.path.dirname(self.cur_dir.rstrip("\\/")) or self.cur_dir
        if parent and parent != self.cur_dir:
            self._browse(parent)

    def _on_text(self, _t: str):
        self._sync_search_icon()
        self._sync_clear_button()
        self._show_list(); self.popup.hide(); self.debounce.start()
        self.bubble.hide(); self.ws_timer.stop(); self._bubble_text = self._ws_text = ""

    def _sync_search_icon(self):
        """The mark sits in the search bar; it changes to a clue about the active query type."""
        if not hasattr(self, "search_icon"):
            return
        q = self.edit.text().strip().casefold()
        if self._quick_ai:
            name, color = "sparkle", theme.ACCENT
        elif q.startswith(";") and q:
            name, color = "snippet", theme.ACCENT
        elif q.startswith(("clip", "/c", "paste")):
            name, color = "clipboard", theme.ACCENT
        elif q.startswith(("/t", "translate")):
            name, color = "translate", theme.ACCENT
        elif self.mode is Mode.FILES:
            name, color = "folder", theme.ACCENT
        else:
            name, color = "mark", theme.ACCENT
        self.search_icon.setPixmap(icons.glyph(name, 24, color))

    def _animate_focus(self, target: float):
        fx = getattr(self, "_focus_fx", None)
        if fx is None:
            return
        anim = getattr(self, "_focus_anim", None)
        if anim is None or not getattr(self, "_animate", False):
            if anim is not None:
                anim.stop()
            fx.setOpacity(target)
            return
        anim.stop()
        anim.setStartValue(fx.opacity())
        anim.setEndValue(target)
        anim.start()

    def _show_list(self):
        if self.stack.currentIndex() != 0:
            self._ai_gen += 1                       # abandon any streaming answer
            self.stack.setCurrentIndex(0)
            fade_in(self.list, self._animate, 120)
            self._on_selection()
            self._fit_list()                        # give back the room the answer page took
            self._fit_window()

    def _type_menu(self) -> QMenu:
        """The 'All Types' menu: which kinds of result to show, and which file types."""
        menu = QMenu(self)
        menu.setStyleSheet(theme.QSS)
        kinds = (("All Types", None), ("Apps", Kind.APP), ("Files", Kind.FILE),
                 ("Folders", Kind.FOLDER), ("Commands", Kind.COMMAND), ("Web", Kind.WEB),
                 ("Clipboard", Kind.CLIPBOARD), ("Notes && answers", Kind.AI))
        for label, kind in kinds:
            action = menu.addAction(label)
            action.setCheckable(True)
            action.setChecked(self._type_filter is kind and self._file_type is None)
            action.triggered.connect(lambda _c=False, k=kind: self._set_type_filter(k))
        menu.addSeparator()
        head = menu.addAction("File types")
        head.setEnabled(False)
        any_file = menu.addAction("Any file type")
        any_file.setCheckable(True)
        any_file.setChecked(self._file_type is None)
        any_file.triggered.connect(lambda _c=False: self._set_file_type(None))
        for label in FILE_TYPES:
            action = menu.addAction(label)
            action.setCheckable(True)
            action.setChecked(self._file_type == label)
            action.triggered.connect(lambda _c=False, l=label: self._set_file_type(l))
        return menu

    def _open_type_menu(self):
        menu = self._type_menu()
        menu.exec(self.search_wrap.mapToGlobal(QPoint(self.search_wrap.width() - 40, self.search_wrap.height())))

    def _set_type_filter(self, kind):
        """Only show one kind of result (or all of them)."""
        self._type_filter = kind
        self._file_type = None
        self._update_type_button()
        self._refresh()

    def _set_file_type(self, label: str | None):
        """Only show one kind of file (PDF, Images, Code, ...) in the main search."""
        self._file_type = label or None
        self._type_filter = None
        self._update_type_button()
        self._refresh()

    def _update_type_button(self):
        """The button says what is being shown: all types, a kind, or a file type."""
        if self._file_type:
            label = self._file_type
        elif self._type_filter is not None:
            label = self._type_filter.value.capitalize()
        else:
            label = "All Types"
        self.type_btn.setText(f" {label}  ⌄")
        self.type_btn.setIcon(self._qicon("list", theme.ACCENT if (self._file_type or self._type_filter) else theme.MUTED))
    def _filter_results(self, results: list[Result]) -> list[Result]:
        """Apply the 'All Types' menu to the rows the plugins returned."""
        if self._type_filter is not None:
            results = [r for r in results if r.kind is self._type_filter]
        if self._file_type:
            group = FILE_TYPES[self._file_type]
            results = [r for r in results if r.kind is Kind.FILE and extension_of(r.target) in group]
        return results

    # ------------------------------------------------------------------ search
    def _context(self) -> SearchContext:
        exts = FILE_TYPES.get(self._file_type or "", ())
        return SearchContext(self.mode, self.cur_dir if self.mode is Mode.FILES else "",
                             exts=exts,
                             only_folders=self._type_filter is Kind.FOLDER,
                             only_files=self._type_filter is Kind.FILE)

    def _refresh(self):
        self._gen += 1
        gen, q, ctx = self._gen, self.edit.text().strip(), self._context()
        self.bridge.latest = gen
        if self._quick_ai and not q:
            self._apply(gen, q, [Result(title="Ask Gemini", subtitle="Type a question, then press Enter",
                                        kind=Kind.AI, action=ActionType.ASK_AI, target="", badge="Quick AI",
                                        score=900.0, details={"mode": "ask", "query": ""})])
            return
        router = self.s.router
        # Results are delivered as the plugins finish, so the quick ones are on screen
        # straight away while a slow plugin (a file scan) is still working.
        if q or ctx.mode is Mode.FILES:
            self.bridge.submit_streaming(gen, q, lambda partial: router.search(q, ctx, on_partial=partial))
        elif self._compact:
            # The small window stays out of the way: no pinned, recent or suggested
            # apps, just the search bar until there is something to show.
            self.bridge.submit(gen, q, lambda: [])
        else:
            self.bridge.submit(gen, q, lambda: router.home(ctx))

    def _apply(self, gen: int, q: str, results: list[Result]):
        if gen != self._gen:
            return
        results = self._with_shortcut_targets(results)
        results = self._filter_results(results)
        self.model.set_results(results, sections=bool(q), searched=bool(q))
        self._fit_list()
        i = self.model.first_selectable()
        if i >= 0:
            self.list.setCurrentIndex(self.model.index(i))
        self.list.scroller.scroll_to(0); self.list.verticalScrollBar().setValue(0)
        self._update_hint(results)
        self._on_selection()
        warm_icons(results)
        self._fit_window()
        if self._reveal_pending:
            self._reveal_pending = False
            self.list.start_reveal()
        # Nothing local (only the web fallback row): offer what the OS index knows, in a card
        # that pops out of the band. A card for an older query, or for a query that has since
        # found local files, goes away.
        only_web = all(r.kind in (Kind.WEB, Kind.INFO) for r in results)
        if self.bubble.isVisible() and (q != self._bubble_text or not only_web):
            self.bubble.hide()
        if q and only_web and not self._quick_ai and len(q) > 1:
            if q != self._ws_text:
                self._ws_text = q
                self.ws_timer.stop(); self.ws_timer.start()
        else:
            self.ws_timer.stop()

    def _apply_partial(self, gen: int, q: str, results: list[Result]):
        """Show what has arrived so far, without disturbing the selection.

        The final answer (from `done`) replaces this, so the list is only ever a preview
        of a search that is still running.
        """
        if gen != self._gen or not results:
            return
        results = self._with_shortcut_targets(results)
        results = self._filter_results(results)
        current = self.current()
        keep = current.id if current is not None else None
        self.model.set_results(results, sections=bool(q), searched=bool(q))
        self._fit_list()
        i = self.model.first_selectable()
        if keep:
            for row, r in enumerate(self.model.rows):
                if r.result is not None and r.result.id == keep:
                    i = row
                    break
        if i >= 0:
            self.list.setCurrentIndex(self.model.index(i))
        self._update_hint(results)
        self._on_selection()
        # Window resizing is deferred to the final _apply to avoid layout thrashing
        # while plugins stream in their partial results.

    def _with_shortcut_targets(self, results: list[Result]) -> list[Result]:
        """Fill in shortcut targets for pinned/recent apps saved before the arrow-overlay fix."""
        index = getattr(self.s, "index", None)
        if index is None:
            return results
        lookup = getattr(index, "lookup", None)
        if callable(lookup):
            targets, fresh = lookup()
        else:                                   # a test double that only has entries()
            entries = index.entries()
            targets = {e.target.casefold(): e.details["Target"] for e in entries if e.details.get("Target")}
            fresh = {e.target.casefold(): e.details for e in entries}
        if not targets and not fresh:
            return results
        out = []
        for r in results:
            if r.kind is Kind.APP and not r.details.get("Target") and r.target.lower().endswith(".lnk"):
                target = targets.get(r.target.casefold())
                if target:
                    r = replace(r, details={**r.details, "Target": target})
            if r.kind is Kind.APP:
                # A Store update moves the package, so saved rows can point at a folder that no
                # longer exists. Take the details of the app that is installed now.
                current = fresh.get(r.target.casefold())
                if current:
                    updated = {k: v for k, v in current.items()
                               if k in ("Target", "Path", "ID", "Version", "Icon") and v}
                    if updated and any(r.details.get(k) != v for k, v in updated.items()):
                        r = replace(r, details={**r.details, **updated})
            out.append(r)
        return out

    def _update_hint(self, results: list[Result]):
        # The calculator shows its answer on the card itself, so the field stays clean.
        self.hint.hide()

    def _query_index(self):
        """Ask Windows Search for the query the local plugins came back empty on."""
        text = self._ws_text
        if not text or text != self.edit.text().strip():
            return
        self._ws_gen += 1
        self.ws_bridge.latest = self._ws_gen
        self.ws_bridge.submit(self._ws_gen, text, lambda: winsearch.search(text, 6))

    def _indexed_hits(self, gen: int, text: str, hits: list):
        if (gen != self._ws_gen or not hits or text != self.edit.text().strip()
                or not self.isVisible()):
            return
        anchor = QRect(self.search_wrap.mapToGlobal(QPoint(0, 0)), self.search_wrap.size())
        count = f"{len(hits)} indexed match" + ("" if len(hits) == 1 else "es")
        self._bubble_text = text
        self.bubble.open_at(anchor, hits, f"Windows Search  ·  {count}", self._animate)

    def _open_indexed(self, path: str):
        """A bubble row was clicked: open the file, then get out of the way like any other launch."""
        self.bubble.hide(); self._bubble_text = ""
        opener = getattr(os, "startfile", None)
        if opener is None:
            self._toast("Opening files is Windows-only."); return
        try:
            opener(path)
        except OSError:
            self._toast("That file has moved or been deleted."); return
        self._dismiss(sound=False)

    def _warm_tick(self):
        """Swap the letter tiles for the real icons as the background worker catches up."""
        generation = warm_generation()
        if self.isVisible() and (warm_pending() or generation != self._warm_gen):
            self._warm_gen = generation
            self.list.viewport().update()

    def _fade_hint(self, widget):
        """Staggered hint fade; the widget may already be gone if the user arrows quickly."""
        try:
            fade_in(widget, True, 130)
        except RuntimeError:
            pass

    # ------------------------------------------------------------------ selection / footer
    def current(self) -> Result | None:
        return self.model.result_at(self.list.currentIndex().row()) if self.list.currentIndex().isValid() else None

    def _on_selection(self):
        r = self.current()
        # The launcher has no footer: the shortcuts live on the highlighted row
        # itself, the way the reference shows them.
        caps: list[str] = []
        if r is not None:
            if self.preview.previewable(r):
                caps.append("Ctrl Q")
            if r.kind in (Kind.APP, Kind.FILE, Kind.FOLDER):
                caps.append("Ctrl K")
        self.list.row_hints = caps
        self.list.viewport().update()
        self._sync_details_pane(r)
        if r is None:
            return
        if self._details_on:
            self._show_details()
        if self._preview_on:
            self._show_preview()
        elif self._ql_path and self.preview.previewable(r):
            quicklook.switch_preview(r.target)      # the preview follows the highlighted file

    def _sync_details_pane(self, r: Result | None):
        """Keep the built-in right column in step with the highlighted row."""
        try:
            if r is None:
                self.details_pane._empty()
                return
            self.details_pane.fill(r, pinned=self.s.state.is_pinned(r.id),
                                   is_recent=self.s.state.is_recent(r.id), uses=self.s.state.uses(r.id))
        except Exception:
            log.debug("couldn't build the details column", exc_info=True)

    def _pane_action(self, action_id: str):
        if action_id == "more":
            self._open_actions()
        else:
            self._run_action(action_id)
            self._sync_details_pane(self.current())

    # ------------------------------------------------------------------ activation
    def _activate(self, elevated: bool = False):
        r = self.current()
        if r is None:
            self._toast("Nothing selected"); return
        out = self.s.controller.activate(r, elevated=elevated)
        self._handle(out, r)

    def _handle(self, out: Outcome, r: Result):
        st = out.status
        if st in (Status.OPENED, Status.BROWSED) and r.kind in (Kind.FILE, Kind.FOLDER):
            # The own index learns what actually gets opened, the way Raycast's ranking does.
            self.s.file_plugin.note_open(r.target)
        if st is Status.BROWSED:
            if self.mode is Mode.APPS:
                self._set_mode(Mode.FILES, refresh=False)
            self._browse(out.message)
        elif st is Status.ASK:
            if out.data.get("auto_translate"):
                self._translate_auto(out.message, out.data)
            else:
                self._ask(out.message, out.data.get("mode", "ask"), bool(out.data.get("use_clipboard")))
        elif st is Status.SETTINGS:
            self.open_settings()
        elif st is Status.FEATURE:
            self.open_feature(out.message)
        elif st is Status.NOTES:
            self.open_notes(out.data.get("note_id") or "", bool(out.data.get("new")))
        elif st is Status.CALCULATOR:
            self._open_calculator(out.message)
        elif st is Status.TIMER:
            self._toast(out.message, 2600)
        elif st is Status.TOOLED:
            self._toast(out.message, 4000)
        elif st in (Status.LAUNCHED, Status.OPENED):
            self._sounds.play("launch")
            self._dismiss(sound=False)
        elif st is Status.COPIED:
            self._sounds.play("copy")
            msg = "Copied to clipboard" if r.kind is Kind.CLIPBOARD else out.message
            self._toast(msg, 900); QTimer.singleShot(650, lambda: self._dismiss(sound=False))
        elif st is Status.CANCELLED:
            pass                                    # user said no; stay put
        else:                                       # FAILED / DENIED: always say why
            self._sounds.play("error")
            self._toast(out.message or "That couldn't be opened.", 4000)

    def _confirm(self, result: Result, decision: LaunchDecision) -> bool:
        self._modal_open = True
        try:
            dlg = ConfirmRunDialog(result, decision, self)
            dlg.setStyleSheet(theme.QSS)
            return dlg.exec() == dlg.DialogCode.Accepted
        finally:
            self._modal_open = False
            self.activateWindow(); self.edit.setFocus()

    def _toast(self, text: str, ms: int = 2500):
        self.toast.setText(text); self.toast.setFixedWidth(min(self.width() - 60, 520)); self.toast.adjustSize()
        target = QPoint((self.width() - self.toast.width()) // 2, self.height() - self.toast.height() - 56)
        self._toast_anim.stop()
        self._toast_fading = False
        self._toast_target = target
        self._toast_fx.setOpacity(1.0)
        if self._animate:
            self._toast_start = QPoint(target.x(), target.y() + 10)
            self.toast.move(self._toast_start)
            self._toast_fx.setOpacity(0.0)
            self._toast_anim.setDuration(160)
            self._toast_anim.setStartValue(0.0); self._toast_anim.setEndValue(1.0)
        else:
            self._toast_start = target
            self.toast.move(target)
        self.toast.raise_(); self.toast.show()
        if self._animate:
            self._toast_anim.start()
        self.toast_timer.start(ms)

    def _apply_toast(self, v: float):
        self.toast.move(self._toast_start.x(),
                        int(round(self._toast_start.y() + (self._toast_target.y() - self._toast_start.y()) * v)))
        self._toast_fx.setOpacity(max(0.0, min(1.0, v)))

    def _fade_toast_out(self):
        if not self._animate:
            self.toast.hide(); return
        self._toast_anim.stop()
        self._toast_fading = True
        self._toast_start = self._toast_target
        self._toast_anim.setDuration(130)
        self._toast_anim.setStartValue(self._toast_fx.opacity()); self._toast_anim.setEndValue(0.0)
        self._toast_anim.start()

    def _toast_finished(self):
        if self._toast_fading:
            self._toast_fading = False
            self.toast.hide()
            self._toast_fx.setOpacity(1.0)

    def _on_timer_fired(self, label: str):
        """Called from the timer thread via a queued signal: the toast must be built on the UI thread."""
        self._sounds.play("timer")
        if not self._sounds.enabled:
            QApplication.beep()
        message = f"⏰ Timer finished: {label}" if label else "⏰ Timer finished"
        if not self.isVisible():
            self.summon()
        self._toast(message, 6000)

    def _dismiss(self, animate: bool = True, sound: bool = True):
        self.popup.hide(); self.details.hide(); self.preview.hide(); self.help.hide()
        self.translate.hide(); self.bubble.hide()
        self._details_on = self._preview_on = False
        if self._ql_path:
            self._close_quicklook()             # the preview goes away with the launcher
        if sound and self.isVisible() and not self._closing:
            self._sounds.play("close")
        if not self.isVisible():
            self._closing = False
            return
        if not animate or not self._animate:
            self._hide_now(); return
        if self._closing:
            return
        interrupting = self._intro_anim.state() == QVariantAnimation.State.Running
        if not interrupting:
            self._full_geo = self.geometry()        # close from the size currently on screen
        self._intro_anim.stop()
        self._closing = True
        if interrupting and self._full_geo.isValid():
            # Reverse from the frame on screen instead of snapping fully open first.
            g = self.geometry()
            box = (float(g.x()), float(g.y()), float(g.width()), float(g.height()))
            t = anim.match_outro(self._full_box(), box)
            self._outro_anim.setStartValue(t)
            self._outro_anim.setDuration(max(30, int(anim.OUTRO_MS * (1.0 - t))))
        else:
            self._outro_anim.setStartValue(0.0)
            self._outro_anim.setDuration(anim.OUTRO_MS)
        self._outro_anim.start()

    # ------------------------------------------------------------------ opening / closing motion
    def _panel_radius(self) -> float:
        return float(RADIUS)

    def _set_content_alpha(self, alpha: float, drop: bool = False) -> None:
        alpha = max(0.0, min(1.0, alpha))
        if drop and alpha >= 0.999:
            if self._content_fx is not None:
                self._content_fx = None
                self.content.setGraphicsEffect(None)
            return
        if self._content_fx is None:
            if alpha >= 0.999:
                return
            self._content_fx = QGraphicsOpacityEffect(self.content)
            self._content_fx.setOpacity(alpha)
            self.content.setGraphicsEffect(self._content_fx)
        else:
            self._content_fx.setOpacity(alpha)

    def _set_anim_geometry(self, x: float, y: float, w: float, h: float) -> None:
        w, h = max(2, int(round(w))), max(2, int(round(h)))
        self.setFixedSize(w, h)
        self.move(int(round(x)), int(round(y)))

    def _full_box(self) -> tuple[float, float, float, float]:
        g = self._full_geo
        return float(g.x()), float(g.y()), float(g.width()), float(g.height())

    def _apply_intro(self, value) -> None:
        if not self._full_geo.isValid():
            return
        t = float(value)
        x, y, w, h = anim.intro_box(self._full_box(), t)
        self._set_anim_geometry(x, y, w, h)
        self._radius = anim.box_radius(w, h, self._panel_radius(), anim.intro_height(t))
        self.setWindowOpacity(anim.intro_alpha(t))
        self._set_content_alpha(anim.intro_content(t))
        self.update()

    def _apply_outro(self, value) -> None:
        if not self._full_geo.isValid():
            return
        t = float(value)
        x, y, w, h = anim.outro_box(self._full_box(), t)
        self._set_anim_geometry(x, y, w, h)
        self._radius = anim.box_radius(w, h, self._panel_radius(), 1.0 - anim.outro_height(t))
        self.setWindowOpacity(anim.outro_alpha(t))
        self._set_content_alpha(anim.outro_content(t))
        self.update()

    def _release_size(self) -> None:
        self.setMinimumSize(0, 0)
        self.setMaximumSize(16777215, 16777215)
        self.setFixedWidth(self.COMPACT_W if self._compact else self.WIDTH)

    def _finish_intro(self) -> None:
        self._intro_anim.stop()
        self._release_size()
        if self._full_geo.isValid():
            self.move(self._full_geo.topLeft()); self.resize(self._full_geo.size())
        self._radius = self._panel_radius()
        self.setWindowOpacity(1.0)
        self._set_content_alpha(1.0, drop=True)
        self._fit_window()                   # the results may have arrived meanwhile
        self.update()
        self.edit.setFocus()

    def _force_foreground(self):
        """Steal focus from whatever app had it so keystrokes land in the launcher."""
        try:
            import ctypes
            hwnd = int(self.winId())
            fg = ctypes.windll.user32.GetForegroundWindow()
            fg_thread = ctypes.windll.user32.GetWindowThreadProcessId(fg, None)
            cur_thread = ctypes.windll.kernel32.GetCurrentThreadId()
            if fg_thread and fg_thread != cur_thread:
                ctypes.windll.user32.AttachThreadInput(fg_thread, cur_thread, True)
            ctypes.windll.user32.AllowSetForegroundWindow(-1)   # ASFW_ANY
            ctypes.windll.user32.SetForegroundWindow(hwnd)
            ctypes.windll.user32.BringWindowToTop(hwnd)
            self.raise_()
            self.activateWindow()
            self.edit.setFocus()
            if fg_thread and fg_thread != cur_thread:
                ctypes.windll.user32.AttachThreadInput(fg_thread, cur_thread, False)
        except Exception:
            try:
                self.raise_(); self.activateWindow(); self.edit.setFocus()
            except Exception:
                pass

    def _hide_now(self) -> None:
        self._intro_anim.stop(); self._outro_anim.stop()
        self._closing = False
        self.help.hide()
        self.hide()
        self.setWindowOpacity(1.0)
        self._release_size()
        if self._full_geo.isValid():
            self.move(self._full_geo.topLeft()); self.resize(self._full_geo.size())
        self._radius = self._panel_radius()
        self._set_content_alpha(1.0, drop=True)

    def _outro_done(self) -> None:
        self._hide_now()

    def _begin_intro(self, resume_box=None) -> None:
        """Start the entrance; `resume_box` (the on-screen box when a closing animation
        is interrupted) resumes from that frame instead of snapping back to the dot."""
        self._intro_anim.stop(); self._outro_anim.stop()
        self._closing = False
        self._radius = self._panel_radius()
        t = anim.match_intro(self._full_box(), resume_box) if resume_box and self._full_geo.isValid() else 0.0
        self._set_content_alpha(anim.intro_content(t))
        if t > 0.0:
            self._intro_anim.setStartValue(t)
            self._intro_anim.setDuration(max(30, int(anim.INTRO_MS * (1.0 - t))))
        else:
            self._intro_anim.setStartValue(0.0)
            self._intro_anim.setDuration(anim.INTRO_MS)
            x, y, w, h = anim.intro_box(self._full_box(), 0.0)
            self._set_anim_geometry(x, y, w, h)
            self.setWindowOpacity(0.0)
        self.show(); self.raise_(); self.activateWindow(); self.edit.setFocus()
        self._force_foreground()
        self._intro_anim.start()

    # ------------------------------------------------------------------ clipboard
    def _snippets(self):
        return snippets_from(self.s.settings.value.snippets)

    def _expand_snippet(self, snippet):
        """Space/Tab after an exact trigger: show the value, copy it, and toast."""
        value = expand_tokens(snippet.value).replace("\r\n", "\n").replace("\r", "\n")
        single = " ".join(line.strip() for line in value.splitlines() if line.strip()) or value
        self.edit.setText(single)
        self.edit.setCursorPosition(len(single))
        QGuiApplication.clipboard().setText(value)
        if getattr(self.s, "clipboard", None) is not None:
            self.s.clipboard.add(value)
        self._sounds.play("copy")
        self._toast(f"{snippet.label or snippet.trigger} copied", 1100)
        self._refresh()

    def _copy_to_clipboard(self, text: str):
        QGuiApplication.clipboard().setText(text)
        if getattr(self.s, "clipboard", None) is not None:
            self.s.clipboard.add(text)

    def _capture_clipboard(self):
        """Remember what was copied: text and pictures alike."""
        hist = getattr(self.s, "clipboard", None)
        if hist is None:
            return
        cb = QGuiApplication.clipboard()
        if cb is None or cb.mimeData() is None:
            return
        data = cb.mimeData()
        if data.hasText():
            hist.add(cb.text())
            return
        if data.hasImage():
            path = self._save_clipboard_image(cb.image())
            if path:
                hist.add_image(path, "Clipboard image")

    def _save_clipboard_image(self, image) -> str:
        """Write a copied picture to disk so it can be previewed later."""
        if image is None or image.isNull():
            return ""
        try:
            folder = Path(getattr(self.s.settings, "path", "") or ".").parent / "clipboard"
            folder.mkdir(parents=True, exist_ok=True)
            stamp = time.strftime("%Y%m%d-%H%M%S")
            path = folder / f"clip-{stamp}-{int(time.time() * 1000) % 1000}.png"
            if not image.save(str(path), "PNG"):
                return ""
            self._prune_clipboard_images(folder)
            return str(path)
        except Exception:
            log.debug("couldn't save the clipboard image", exc_info=True)
            return ""

    @staticmethod
    def _prune_clipboard_images(folder: Path, keep: int = 40) -> None:
        try:
            files = sorted(folder.glob("clip-*.png"), key=lambda p: p.stat().st_mtime, reverse=True)
            for old in files[keep:]:
                old.unlink(missing_ok=True)
        except OSError:
            pass

    def _open_calculator(self, seed: str = ""):
        """Show the launcher's own calculator, seeded with a sum when one was typed."""
        if self.calculator_panel is None:
            from .calculator_panel import CalculatorPanel
            self.calculator_panel = CalculatorPanel()
            self.calculator_panel.on_copy = self._copy_to_clipboard
        self.calculator_panel.animate = self._animate
        anchor = self.geometry()
        self._dismiss(sound=False)
        self.calculator_panel.show_at(anchor, seed)

    def _open_clipboard(self):
        """Show the clipboard history: in the launcher, or in its own window."""
        if self.clipboard_panel is not None:
            self.clipboard_panel.show_history(self.geometry())
            return
        self._enter_clipboard_view()
        self._refresh()

    def _enter_clipboard_view(self):
        if self.mode is not Mode.APPS:
            self._set_mode(Mode.APPS, refresh=False)
        self._quick_ai = False; self.ai_chip.hide(); self.search_icon.show()
        self.edit.setPlaceholderText("Search clipboard history...")
        self.edit.setText("clip ")
        self.edit.setCursorPosition(len(self.edit.text()))
        self._sync_search_icon()
        self.edit.setFocus()

    def summon_clipboard(self):
        """Global Alt+V: open the launcher straight on clipboard history."""
        self.summon(query="clip ")

    # ------------------------------------------------------------------ actions
    def _pin(self):
        r = self.current()
        if r and r.kind in (Kind.APP, Kind.FILE):
            pinned = self.s.state.toggle_pin(r)
            self._toast("Pinned to top" if pinned else "Unpinned", 1200)
            if not self.edit.text() and self.mode is Mode.APPS:
                self._refresh()

    def _remove_recent(self):
        r = self.current()
        if r and self.s.state.is_recent(r.id):
            self.s.state.remove_recent(r.id)
            self._toast("Removed from recents", 1200); self._refresh()

    def _uninstall_app(self):
        r = self.current()
        if r is None or r.kind is not Kind.APP:
            return
        target = r.target or ""
        try:
            if target.lower().startswith("shell:"):
                # UWP / Store app: ask Windows to remove the package.
                name = target.split("\\", 1)[-1]
                subprocess.Popen(["powershell.exe", "-NoProfile", "-Command",
                                 f"Get-AppxPackage -Name '*{name}*' | Remove-AppxPackage"],
                                 creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            else:
                # Desktop app: hand off to Windows' Apps & Features list.
                if hasattr(os, "startfile"):
                    os.startfile("ms-settings:appsfeatures")  # type: ignore[attr-defined]
        except Exception:
            log.exception("uninstall failed")
        if self.s.state.is_recent(r.id):
            self.s.state.remove_recent(r.id)
        self._toast("Uninstall started", 1800); self._refresh()

    # ---- quick actions
    def _run_action(self, action_id: str):
        r = self.current()
        if r is None:
            return
        c = self.s.controller
        if action_id == "open": self._activate()
        elif action_id == "run_admin": self._activate(elevated=True)
        elif action_id == "pin" or action_id == "unpin": self._pin()
        elif action_id == "remove_recent": self._remove_recent()
        elif action_id == "uninstall": self._uninstall_app()
        elif action_id in ("reveal", "copy_path", "copy_name", "copy_uri"):
            out = (c.reveal(r) if action_id == "reveal" else
                   c.copy_path(r) if action_id == "copy_path" else
                   c.copy_name(r) if action_id == "copy_name" else c.copy_uri(r))
            if out.status is Status.FAILED:
                self._toast(out.message, 3000)
            elif out.status is Status.COPIED:
                self._toast(out.message, 1100)
            else:
                self._dismiss()
        elif action_id.startswith("ai_"):
            mode = action_id[3:]
            self._ai_action("sum" if mode == "summarize" else mode, r)
        elif action_id == "shortcut":
            self._assign_shortcut(r)
        elif action_id == "open_in_vscode":
            self._open_workspace(r, "vscode")
        elif action_id == "open_in_terminal":
            self._open_workspace(r, "terminal")
        elif action_id == "copy_result":
            self._copy_to_clipboard(r.target)
            self._toast("Copied the result", 1200)
        elif action_id == "switch_device":
            out = self.s.controller.activate(r)
            self._handle(out, r)
        elif action_id in ("zip", "extract", "size", "dupes", "terminal"):
            out = c.run_tool_for(action_id, r)
            if out.status is Status.FAILED:
                self._toast(out.message, 3500)
            else:
                self._handle(out, r)
        elif action_id == "checksum":
            self._checksum(r)
        elif action_id in ("rename", "duplicate", "move_to", "delete", "new_folder", "new_file"):
            self._file_op(action_id, r)
        elif action_id == "open_with":
            path = self.s.controller.resolve_path(r)
            if path:
                # Windows' own "Open with" dialog: the picker people already know.
                subprocess.Popen(["rundll32.exe", "shell32.dll,OpenAs_RunDLL", path])
            self._dismiss()

    # ------------------------------------------------------------------ file operations
    def _checksum(self, r: Result):
        """SHA-256 of the file, copied to the clipboard (a big file is hashed off the UI thread)."""
        path = self.s.controller.resolve_path(r)
        if not path or not os.path.isfile(path):
            self._toast("There's no file here to hash", 2000); return
        self._checksum_bridge.submit(path)
        self._toast("Hashing…", 1200)

    def _checksum_done(self, path: str, digest: str):
        if not digest:
            self._toast("That file couldn't be read", 2500); return
        self._copy_to_clipboard(digest)
        self._toast(f"SHA-256 copied  ·  {digest[:12]}…", 2500)

    def _file_op(self, op: str, r: Result):
        """Rename / duplicate / move / delete / new item, each one step away from undo."""
        from ..core import filedit
        c = self.s.controller
        path = c.resolve_path(r)
        if not path:
            self._toast("There's no file here.", 2200); return
        parent = path if os.path.isdir(path) else os.path.dirname(path)
        try:
            if op == "duplicate":
                dest = filedit.duplicate(path)
                self._toast(f"Duplicated as {os.path.basename(dest)}", 2400)
            elif op == "rename":
                name, ok = QInputDialog.getText(self, "Rename", "New name:", text=os.path.basename(path.rstrip("\\/")))
                if not ok or not name.strip():
                    return
                dest = filedit.rename(path, name)
                self._toast(f"Renamed to {os.path.basename(dest)}", 2400)
            elif op == "move_to":
                dest_dir = QFileDialog.getExistingDirectory(self, "Move to folder", parent)
                if not dest_dir:
                    return
                dest = filedit.move(path, dest_dir)
                self._toast(f"Moved to {os.path.basename(dest)}", 2400)
            elif op == "delete":
                if self.s.trash_dir is None:
                    self._toast("The trash folder isn't available", 2200); return
                entry = filedit.trash(path, str(self.s.trash_dir))
                self._last_trash = entry
                self._toast("Deleted  ·  Ctrl+Z brings it back", 3000)
            elif op in ("new_folder", "new_file"):
                default = "New folder" if op == "new_folder" else "New file.txt"
                name, ok = QInputDialog.getText(self, "New folder" if op == "new_folder" else "New file",
                                                "Name:", text=default)
                if not ok or not name.strip():
                    return
                made = (filedit.new_folder(parent, name) if op == "new_folder"
                        else filedit.new_file(parent, name))
                self._toast(f"Created {os.path.basename(made)}", 2200)
        except (OSError, ValueError) as e:
            self._toast(str(e), 3500)
            return
        self._refresh()

    def _undo_delete(self) -> bool:
        """Ctrl+Z after a delete: put the last trashed item back. True when something came back."""
        from ..core import filedit
        entry = self._last_trash
        if entry is None:
            return False
        self._last_trash = None
        try:
            back = filedit.restore(entry)
        except OSError as e:
            self._toast(f"Couldn't restore it: {e}", 3000)
            return True
        self._toast(f"Restored {os.path.basename(back)}", 2200)
        self._refresh()
        return True

    def _open_workspace(self, r: Result, app: str):
        """Open the project behind a row in an editor."""
        from dataclasses import replace as _replace
        out = self.s.controller.activate(_replace(r, details={**r.details, "app": app}))
        self._handle(out, r)

    def _ai_action(self, mode: str, r: Result):
        """Summarize / explain / translate the text of the selected file."""
        path = self.s.controller.resolve_path(r)
        if not path:
            self._toast("There's no file here.", 2200); return
        try:
            text = extract_text(path, limit=60_000)
        except Exception:
            text = None
        if not text or not text.strip():
            self._toast("That file doesn't contain readable text.", 2600); return
        self._ask(text, mode)

    def _open_actions(self):
        r = self.current()
        if r is None:
            return
        specs = actions_for(r, pinned=self.s.state.is_pinned(r.id), is_recent=self.s.state.is_recent(r.id))
        if not self.popup.open_with(specs):
            self._toast("No actions for this item", 1200)

    def _details_action(self, action_id: str):
        """A row in the Ctrl+I panel was clicked: run it, then refresh or close the panel."""
        self._run_action(action_id)
        self._sync_details_pane(self.current())
        if self._details_on and self.details.isVisible():
            self._show_details()

    _SHORTCUT_KINDS = {Kind.APP: "app", Kind.FEATURE: "feature", Kind.WEB: "url",
                       Kind.FILE: "file", Kind.FOLDER: "file"}

    def _assign_shortcut(self, r: Result | None):
        """Pick a global hotkey for a row: an app, a feature, a web address or a file.

        The launcher stays closed when it fires; the dispatcher in `app.py` opens whatever the
        record's kind says.
        """
        if r is None or r.kind not in self._SHORTCUT_KINDS:
            self._toast("Shortcuts go on apps, features, web links and files", 2000); return
        kind = self._SHORTCUT_KINDS[r.kind]
        target = r.details.get("Target") or r.target
        rows = shortcuts_from(self.s.settings.value.app_shortcuts)
        same = lambda s: s.kind == kind and s.target.casefold() == target.casefold()
        existing = next((s for s in rows if same(s)), None)
        self._modal_open = True
        try:
            dlg = ShortcutDialog(r.title, target, existing.hotkey if existing else "", self)
            dlg.setStyleSheet(theme.QSS)
            if dlg.exec() == dlg.DialogCode.Accepted:
                hotkey = dlg.hotkey
                s = self.s.settings.value
                if hotkey.casefold() in (s.hotkey.casefold(), s.clipboard_hotkey.casefold()):
                    self._toast(f"{hotkey} already belongs to the launcher or clipboard history", 2600)
                    return
                kept = [s for s in shortcuts_from(self.s.settings.value.app_shortcuts)
                        if not same(s) and s.hotkey.casefold() != hotkey.casefold()]
                kept.append(AppShortcut(r.title, target, hotkey, kind))
                self.s.settings.update(replace(self.s.settings.value,
                                               app_shortcuts=[s.to_dict() for s in kept]))
                self.on_shortcuts_changed()
                self._toast(f"{hotkey} now opens {r.title}", 2200)
        finally:
            self._modal_open = False
            self.activateWindow(); self.edit.setFocus()

    # ---- Ask Gemini (inline answer)
    _MODE_LABELS = {"sum": "Summary", "explain": "Explanation", "translate": "Translation"}
    _EMPTY_HINTS = {"fix": "Copy some text first, then run /fix again", "sum": "Copy some text first, then run /sum again",
                    "explain": "Copy some text first, then run /explain again",
                    "translate": "Copy some text first, then run /translate again"}

    def _ask(self, question: str, mode: str = "ask", use_clipboard: bool = False):
        if use_clipboard:
            question = QGuiApplication.clipboard().text()
        if not question.strip():
            self._toast(self._EMPTY_HINTS.get(mode, "Type your question after /g"), 2500)
            return
        client = self.s.ai_client()
        if client is None:
            self.open_settings(); return
        self._ai_gen += 1
        self._ai_mode = mode
        self._answer_text, self._answer_done, self._answer_err = "", False, ""
        shown = question
        if mode == "translate" and "\n\n" in question:
            head, body = question.split("\n\n", 1)
            if head.lower().startswith(("to ", "from ")):
                shown = body                              # don't count the "from X to Y" instruction
        n = len(shown.split())
        if mode == "fix":
            self.answer_head.setText(f"Grammar fix  ·  {n} word{'s' if n != 1 else ''}")
            self.answer.setPlainText("Fixing…")
        elif mode in self._MODE_LABELS:
            self.answer_head.setText(f"{self._MODE_LABELS[mode]}  ·  {n} word{'s' if n != 1 else ''}")
            self.answer.setMarkdown("*Working…*")
        else:
            self.answer_head.setText(f"Gemini  ·  {question}")
            self.answer.setMarkdown("*Thinking…*")
        self.stack.setCurrentIndex(1); self._set_answer_hints()
        self._fit_list()                        # the answer page grows the panel to a reading size
        self._fit_window()
        fade_in(self.answer_page, self._animate, 150)
        self.ai.submit(self._ai_gen, client, question, mode)

    def _translate_auto(self, text: str, data: dict):
        """`/t`: open the translator with the text (or the clipboard) and start on it.

        Google works out the source language itself, so the old "which language is this?"
        question is gone; `/t to french ...` still lands on the named language.
        """
        if not text.strip():
            text = QGuiApplication.clipboard().text()
        if not text.strip():
            self._toast(self._EMPTY_HINTS["translate"], 2500)
            return
        self._open_translator(text.strip(), str(data.get("target") or ""))

    def _open_translator(self, seed: str = "", target: str = ""):
        """The translator window, seeded with `seed` when a feature or a shortcut opened it."""
        self._translate_gen += 1                 # any answer still in flight is now stale
        self._dismiss(sound=False)
        self.translate.animate = self._animate
        self.translate.show_panel(self.geometry(), seed, target)

    def _translate_run(self, text: str, source: str, target: str):
        """The panel asked for a translation: hand it to Google on a worker thread."""
        self._translate_gen += 1
        self._translate_bridge.submit(self._translate_gen, text, source, target,
                                      self.s.settings.translate_key())

    def _translate_done(self, gen: int, text: str, detected: str):
        if gen != self._translate_gen:
            return                            # the text changed again while this was out
        self.translate.set_result(text, detected)

    def _translate_failed(self, gen: int, message: str):
        if gen != self._translate_gen:
            return
        self.translate.set_error(message)

    def _translate_with_gemini(self, text: str, source: str, target: str):
        """The panel's fallback: the Gemini path, when Google is unreachable or refuses."""
        if self.s.ai_client() is None:
            self.translate.set_error("Google Translate did not answer, and Gemini has no key yet "
                                     "(Settings -> AI).")
            return
        self._translate_source, self._translate_target = source, target
        self._ask(translation_request(text, target or "English", source), "translate")

    def _render_answer(self, text: str):
        """Questions get markdown; a grammar fix is plain text so symbols and line breaks stay exactly as returned."""
        if self._ai_mode == "fix":
            self.answer.setPlainText(text)
        else:
            self.answer.setMarkdown(text)

    def _ai_chunk(self, gen: int, text: str):
        if gen != self._ai_gen:
            return
        self._answer_text += text
        bar = self.answer.verticalScrollBar(); stick = bar.value() >= bar.maximum() - 4
        self._render_answer(self._answer_text)
        if stick:
            bar.setValue(bar.maximum())

    def _ai_done(self, gen: int, err: str):
        if gen != self._ai_gen:
            return
        self._answer_done, self._answer_err = True, err
        if err:
            self._render_answer(self._answer_text + (f"\n\n{err}" if self._answer_text else err))
        if self._ai_mode == "translate" and not err and self._answer_text.strip():
            self._show_translation(self._translate_source, self._translate_target)
        self._set_answer_hints()

    def _show_translation(self, source_lang: str, target_lang: str) -> None:
        """Gemini answered for the translator: show it in the translator window."""
        self.translate.show_panel(self.geometry())
        self.translate.set_result(self._answer_text.strip(), "")

    def _set_answer_hints(self):
        """The answer page has its own hint line (the launcher itself has no footer)."""
        while self.answer_hints.count():
            it = self.answer_hints.takeAt(0)
            if it.widget():
                wd = it.widget(); wd.hide(); wd.setParent(None); wd.deleteLater()
        ok = self._answer_done and not self._answer_err and bool(self._answer_text.strip())
        label = {"fix": "Copy fixed text", "sum": "Copy summary", "explain": "Copy explanation",
                 "translate": "Copy translation"}.get(self._ai_mode, "Copy answer")
        for text, key in (((label, "⏎") if ok else ("", "")), ("Back", "Esc")):
            if text:
                self.answer_hints.addWidget(_hint(text), 0, Qt.AlignmentFlag.AlignVCenter)
                self.answer_hints.addWidget(_key(key), 0, Qt.AlignmentFlag.AlignVCenter)
        self.answer_hints.addStretch()

    # ---- streaming caret
    def _answer_enter(self):
        if self._answer_done and not self._answer_err and self._answer_text.strip():
            QGuiApplication.clipboard().setText(self._answer_text.strip())
            self._sounds.play("copy")
            label = {"fix": "Fixed text copied", "sum": "Summary copied", "explain": "Explanation copied",
                     "translate": "Translation copied"}.get(self._ai_mode, "Answer copied")
            self._toast(label, 900); QTimer.singleShot(650, lambda: self._dismiss(sound=False))

    # ---- notes
    def open_notes(self, note_id: str = "", new: bool = False):
        """Open the Notes window: on a note, with a fresh one, or on the list."""
        if self.notes is None:
            self._toast("Notes aren't available.", 1800); return
        if new:
            self.notes.new_note()
        elif note_id:
            self.notes.open_note(note_id)
        else:
            self.notes.open_note()
        self._dismiss(animate=True, sound=False)     # the editor takes the keyboard

    def quick_note(self):
        """The scratchpad hotkey: a floating window onto your notes, ready to type in."""
        if self.quick_note_win is None:
            self._toast("Notes aren't available.", 1800); return
        self.quick_note_win.summon()

    # ---- settings
    def open_feature(self, feature_id: str) -> bool:
        """Open one of the launcher's own surfaces: from a search row, a shortcut or the tray.

        The registry in :mod:`pcassistant.core.features` decides how: a panel, a search prefix a
        plugin already answers to, or a settings page.  A feature is never a dead end.
        """
        f = features.get(feature_id)
        if f is None:
            self._toast("That feature isn't here any more.", 2400)
            return False
        how, arg = f.open
        if how == "settings":
            self.open_settings(arg)
            return True
        if how == "query":
            self.summon(query=arg)
            return True
        if arg == "notes":
            self.open_notes()
            return True
        if arg == "quick_note":
            self.quick_note()
            return True
        self.summon()
        opener = {
            "clipboard": self._open_clipboard,
            "calculator": getattr(self, "_open_calculator", None),
            "translator": getattr(self, "_open_translator", None),
            "help": self._help,
        }.get(arg)
        if opener is not None:
            opener()
            return True
        if arg == "translator":                    # the panel lands in the next milestone; /t works now
            self.summon(query="/t ")
            return True
        self._toast(f"{f.title} isn't wired up yet.", 2400)
        return False

    def open_settings(self, page: str = ""):
        """Own top-level window (not a child of the launcher), so it is never covered by it."""
        self._modal_open = True
        self._dismiss(animate=False, sound=False)          # get the launcher out of the way first
        try:
            dlg = SettingsDialog(self.s.settings, None, file_plugin=getattr(self.s, "file_plugin", None),
                                 page=page)
            dlg.setStyleSheet(theme.QSS)
            if dlg.exec() == dlg.DialogCode.Accepted:
                new = dlg.apply()
                self._sounds.enabled = new.sounds_enabled
                self._animate = bool(new.animations_enabled)
                self.list.animate = self._animate
                self.preview.animate = self._animate
                self.details.animate = self._animate
                for b in self.tab_btns.values():
                    b.animate = self._animate
                self.s.apply_settings()
                self.on_settings_saved(new)
                self.update(); self._refresh()
        finally:
            self._modal_open = False

    def _show_details(self):
        r = self.current()
        if r is None or r.kind in (Kind.CALC, Kind.WEB, Kind.AI, Kind.COMMAND, Kind.INFO):
            self.details.hide(); return
        self.preview.hide(); self._preview_on = False
        self.details.fill(r, pinned=self.s.state.is_pinned(r.id), is_recent=self.s.state.is_recent(r.id),
                          uses=self.s.state.uses(r.id))
        self.details.show_beside(self.geometry(), "solid", self._animate)

    def _toggle_details(self):
        self._details_on = not self._details_on
        self._sounds.play("tick")
        self._show_details() if self._details_on else self.details.hide()

    def _show_preview(self):
        r = self.current()
        if not self.preview.previewable(r) or not self.preview.fill(r):
            self.preview.hide(); return
        self.details.hide(); self._details_on = False
        self.preview.show_quicklook(self.geometry(), self._animate)

    def _close_preview(self):
        self._preview_on = False
        self.preview.hide()
        if self._ql_path:
            self._close_quicklook()

    def _toggle_preview(self):
        r = self.current()
        self._sounds.play("tick")
        if self._use_quicklook():
            self._toggle_quicklook(r)
            return
        if self._preview_on:
            self._preview_on = False; self.preview.hide(); return
        if not self.preview.previewable(r):
            self._toast("Preview works on files and folders", 1500); return
        self._preview_on = True
        self._show_preview()
        if not self.preview.isVisible():
            self._preview_on = False; self._toast("That file can't be previewed (moved or deleted?)", 2500)

    # ------------------------------------------------------------------ Quick Look app
    def _use_quicklook(self) -> bool:
        """Should the real QuickLook app preview files? (Settings → Preview window)"""
        backend = getattr(self.s.settings.value, "preview_backend", "auto")
        if backend == "webengine":
            return False
        if backend == "builtin":               # defensive: settings.sanitized() upgrades this already
            return False
        # "auto" is the built-in window: it shows images, PDFs, documents and plays video/audio itself,
        # so Ctrl+Q does not depend on another app being installed, running and answering.
        return backend == "quicklook"

    def _toggle_quicklook(self, r: Result | None):
        """Hand the file to the QuickLook app; fall back to the built-in preview."""
        if r is None or not self.preview.previewable(r):
            self._toast("Preview works on files and folders", 1500); return
        path = r.target
        if self._ql_path and self._ql_path == path:
            self._close_quicklook(); return
        if quicklook.running():
            self._ql_show(path)
            return
        # QuickLook isn't running: start it and keep trying, without freezing the launcher.
        if not quicklook.launch():
            self._ql_fallback(path)
            return
        self._ql_pending = path
        self._ql_mode = "wait_app"
        self._ql_deadline = time.monotonic() + quicklook.LAUNCH_WAIT
        self._ql_timer.start()
        self._toast("Starting Quick Look…", 1600)

    def _ql_show(self, path: str):
        """Send the file to QuickLook and float its window over the launcher."""
        if not quicklook.send(quicklook.TOGGLE, path):
            self._ql_fallback(path)
            return
        self._ql_path = path
        self._preview_on = False
        self._ql_mode = "place"
        # QuickLook positions its window itself when it opens, so keep nudging it for a moment.
        self._ql_deadline = time.monotonic() + 1.6
        self._ql_timer.start()
        self._ql_place()

    def _ql_place(self) -> bool:
        """Put the QuickLook window in front of the launcher (it is always-on-top too)."""
        if not self._ql_path:
            return False
        geo = self.geometry()
        return quicklook.show_in_front(geo.center().x(), geo.center().y())

    def _ql_poll(self):
        """Called while we wait for QuickLook to start, or for its window to appear."""
        if self._ql_mode == "wait_app":
            if quicklook.running():
                self._ql_timer.stop()
                path, self._ql_pending = self._ql_pending, ""
                if path:
                    self._ql_show(path)
                return
            if time.monotonic() >= self._ql_deadline:
                self._ql_timer.stop()
                path, self._ql_pending = self._ql_pending, ""
                if path:
                    self._ql_fallback(path)
            return
        if self._ql_mode == "place":
            self._ql_place()
            if time.monotonic() >= self._ql_deadline:
                self._ql_timer.stop()
                self._ql_mode = ""

    def _close_quicklook(self):
        """Hide the QuickLook preview and give the z-order back."""
        self._ql_timer.stop()
        self._ql_mode = ""
        self._ql_pending = ""
        self._ql_path = ""
        quicklook.close_preview()
        quicklook.restore_zorder()

    def _ql_fallback(self, path: str):
        """QuickLook is unavailable: show the built-in preview instead."""
        self._ql_pending = ""
        self._toast("Quick Look isn't running — showing the built-in preview", 2800)
        row = Result(os.path.basename(path) or path, Kind.FILE, ActionType.OPEN_PATH, path)
        if self.preview.fill(row):
            self._preview_on = True
            self.details.hide(); self._details_on = False
            self.preview.show_quicklook(self.geometry(), self._animate)
        else:
            self._preview_on = False
            self._toast("That file can't be previewed (moved or deleted?)", 2500)

    def _reindex(self):
        self.s.router.reindex()
        self._toast("Reindexing apps...", 1800)

    def _help(self):
        """F1: open the dedicated two-column shortcuts window (toggle)."""
        self._sounds.play("tick")
        if self.help.isVisible():
            self._close_help(); return
        self.help.show_help(self.geometry(), self._animate)

    def _close_help(self):
        self.help.hide()
        self.edit.setFocus()

    # ------------------------------------------------------------------ keys
    def _move(self, delta: int):
        n = len(self.model.rows)
        if not n:
            return
        i = self.list.currentIndex().row()
        i = (i if i >= 0 else (-1 if delta > 0 else n))
        for _ in range(n):
            i = (i + delta) % n
            if self.model.rows[i].result:
                index = self.model.index(i)
                self.list.setCurrentIndex(index); self.list.scroll_to_index(index)
                return

    def eventFilter(self, obj, ev):
        if obj is self.edit:
            if ev.type() == QEvent.Type.KeyPress:
                return self._on_key(ev)
            if ev.type() == QEvent.Type.FocusIn:
                self._animate_focus(1.0)
            elif ev.type() == QEvent.Type.FocusOut:
                self._animate_focus(0.0)
        return super().eventFilter(obj, ev)

    def _on_key(self, ev) -> bool:
        key, mods = ev.key(), ev.modifiers()
        ctrl = bool(mods & Qt.KeyboardModifier.ControlModifier)
        shift = bool(mods & Qt.KeyboardModifier.ShiftModifier)
        alt = bool(mods & Qt.KeyboardModifier.AltModifier)
        if self.popup.isVisible():                       # Ctrl+K menu owns the keys while open
            if key in (K.Key_Return, K.Key_Enter):
                aid = self.popup.current_id(); self.popup.hide(); self._run_action(aid)
            elif key == K.Key_Down: self.popup.move_sel(1)
            elif key == K.Key_Up: self.popup.move_sel(-1)
            else: self.popup.hide()
            return key in (K.Key_Return, K.Key_Enter, K.Key_Down, K.Key_Up, K.Key_Escape)
        if self.stack.currentIndex() == 1:               # answer page
            if key in (K.Key_Return, K.Key_Enter): self._answer_enter(); return True
            if key == K.Key_Escape: self._show_list(); return True
            if key in (K.Key_Down, K.Key_PageDown): self.answer_scroll.scroll_by(60 if key == K.Key_Down else 240); return True
            if key in (K.Key_Up, K.Key_PageUp): self.answer_scroll.scroll_by(-60 if key == K.Key_Up else -240); return True
        if self._quick_ai and key in (K.Key_Return, K.Key_Enter):
            q = self.edit.text().strip()
            if q:
                self._ask(q)
            else:
                self._toast("Type a question first", 1500)
            return True
        if key in (K.Key_Space, K.Key_Tab) and not ctrl and not shift and not alt:
            snippet = find_exact(self.edit.text(), self._snippets())
            if snippet is not None and expand_tokens(snippet.value).strip():
                self._expand_snippet(snippet); return True
        if key in (K.Key_Return, K.Key_Enter):
            self._activate(elevated=ctrl and shift); return True
        if (ctrl and shift or alt and not ctrl and not shift) and key == K.Key_V: self._open_clipboard(); return True
        if ctrl and shift and key == K.Key_E: self._run_action("reveal"); return True
        if ctrl and shift and key == K.Key_C: self._run_action("copy_path"); return True
        if ctrl and shift and key == K.Key_S: self._run_action("shortcut"); return True
        if ctrl and key == K.Key_K: self._open_actions(); return True
        if ctrl and shift and key == K.Key_T: self._open_type_menu(); return True
        if ctrl and not shift and key == K.Key_Q: self._toggle_preview(); return True
        if self._preview_on and self.preview.handle_media_key(key, ctrl): return True   # Ctrl+Space / Ctrl+← →
        if ctrl and key == K.Key_Comma: self.open_settings(); return True
        if key == K.Key_Down: self._move(1); return True
        if key == K.Key_Up: self._move(-1); return True
        if key == K.Key_Tab:
            if not ctrl and not shift and self.mode is Mode.APPS and not self._quick_ai:
                self._enter_quick_ai(); return True
            self._move(1); return True
        if key == K.Key_Backtab:
            if self._quick_ai: self._exit_quick_ai(); return True
            self._move(-1); return True
        if key == K.Key_PageDown: [self._move(1) for _ in range(5)]; return True
        if key == K.Key_PageUp: [self._move(-1) for _ in range(5)]; return True
        if ctrl and key == K.Key_D: self._pin(); return True
        if ctrl and key == K.Key_Z and not self.edit.text() and self._undo_delete(): return True
        if ctrl and shift and key == K.Key_R: self._remove_recent(); return True
        if ctrl and key == K.Key_R: self._reindex(); return True
        if ctrl and shift and key == K.Key_M: self.toggle_compact(); return True
        if ctrl and key == K.Key_I: self._toggle_details(); return True
        if ctrl and key == K.Key_F: self._toggle_files(); return True
        if key == K.Key_F1: self._help(); return True
        if key == K.Key_F2: self._run_action("rename"); return True
        if key == K.Key_Delete: self._run_action("delete"); return True
        if key == K.Key_Space and not ctrl and not shift and self.stack.currentIndex() == 0:
            if self._preview_on:
                self._preview_on = False; self.preview.hide(); return True
            if not self.edit.text().strip() and self.preview.previewable(self.current()):
                self._toggle_preview(); return True
        if key == K.Key_Backspace and not self.edit.text() and self.mode is Mode.FILES:
            self._go_up(); return True
        if key == K.Key_Escape:
            if self.help.isVisible(): self._close_help()
            elif self._preview_on: self._close_preview()
            elif self._quick_ai: self._exit_quick_ai()
            elif self.edit.text(): self._thump("erase"); self.edit.clear()
            elif self.mode is Mode.FILES: self._set_mode(Mode.APPS)
            else: self._dismiss()
            return True
        cue = self._typing_cue(key, ev.text(), ctrl, alt)
        if cue:
            self._thump(cue, held=ev.isAutoRepeat())           # a soft thump for each character that lands in the field
        return False

    def _typing_cue(self, key, text: str, ctrl: bool, alt: bool) -> str | None:
        """The keystroke cue a key earns: a thump for each character, a lower one for erasing."""
        if alt:
            return None
        if key in (K.Key_Backspace, K.Key_Delete):          # also Ctrl+Backspace/Delete (erase a word)
            return "erase" if self.edit.text() else None    # nothing in the field: nothing was erased
        if ctrl:
            return {K.Key_X: "erase", K.Key_V: "type"}.get(key)     # cut and paste
        return "type" if text and text.isprintable() else None

    def _thump(self, cue: str, held: bool = False) -> None:
        """Play a keystroke cue.  A held key keeps thumping, but at most every 50 ms so it never buzzes."""
        if not getattr(self._sounds, "enabled", False):
            return
        now = time.monotonic()
        if held and now - self._last_thump < 0.05:
            return
        self._last_thump = now
        self._sounds.play(cue)

    # ------------------------------------------------------------------ show / hide
    def summon(self, query: str | None = None):
        """Hotkey / tray entry point: opens fresh on the apps home view, on the chosen monitor.

        `query` pre-fills the search field, which is how Alt+V lands directly on clipboard history.
        """
        was_visible = self.isVisible()
        resume_box = None
        if (self._animate and was_visible
                and self._outro_anim.state() == QVariantAnimation.State.Running):
            g = self.geometry()                    # interrupting a close: resume from this frame
            resume_box = (float(g.x()), float(g.y()), float(g.width()), float(g.height()))
        self._intro_anim.stop(); self._outro_anim.stop()
        self._closing = False
        self._release_size()                       # a previous animation may have pinned the size
        if resume_box is None:
            self.setWindowOpacity(1.0)
            self._set_content_alpha(1.0, drop=True)
        self.popup.hide(); self.help.hide(); self.bubble.hide()
        self._ai_gen += 1; self.stack.setCurrentIndex(0)
        self._set_mode(Mode.APPS, refresh=False)
        self._ql_pending = ""                      # a fresh session always opens a new preview
        if query is not None:
            self.edit.setText(query)
            self.edit.setCursorPosition(len(query))
            if query.casefold().startswith("clip"):
                self.edit.setPlaceholderText("Search clipboard history...")
            self._sync_search_icon()
        self._capture_clipboard()
        self._reveal_pending = True
        self._refresh()
        self.list.start_reveal()
        # The small window opens as just the search bar; it grows when there is
        # something to show.
        self.model.set_results([], sections=False)
        self._fit_list()
        screens = QGuiApplication.screens()
        prim = QGuiApplication.primaryScreen()
        idx = pick_screen([sc.geometry() for sc in screens], QCursor.pos(),
                          screens.index(prim) if prim in screens else 0, self.s.settings.value.monitor)
        scr = screens[idx]
        self._fit_window()                   # measure the panel as it really is
        pos = launcher_position(scr.availableGeometry(), self.size())
        self._full_geo = QRect(pos, self.size())
        if not was_visible:
            self._sounds.play("open")
        if self._animate:
            self._begin_intro(resume_box)
        else:
            self._release_size()
            self.move(pos); self.resize(self._full_geo.size())
            self.show(); self.raise_(); self.activateWindow(); self.edit.setFocus()
            self._force_foreground()

    def toggle(self):
        # A window that never finished its entrance is a 2-pixel speck: treat it as "not shown".
        if self.isVisible() and self.width() > 200 and not self._closing:
            self._dismiss()
        else:
            self.summon()

    def changeEvent(self, e):
        if e.type() == QEvent.Type.ActivationChange:
            if self.isActiveWindow():
                self._was_active = True          # it had the focus, so losing it means "get out of the way"
            elif self.auto_hide:
                QTimer.singleShot(80, self._maybe_hide)
        super().changeEvent(e)

    def hideEvent(self, e):
        self._intro_anim.stop(); self._outro_anim.stop()
        self._closing = False
        self.setWindowOpacity(1.0)
        self._set_content_alpha(1.0, drop=True)
        self._restore_geometry()
        super().hideEvent(e)

    def _restore_geometry(self) -> None:
        """Never leave the window shrunk to a speck (an interrupted entrance would)."""
        if self._full_geo.isValid():
            self._release_size()
            self.move(self._full_geo.topLeft())
            self.resize(self._full_geo.size())

    def _maybe_hide(self):
        if self._was_active and self.isVisible() and not self._closing and not self.isActiveWindow() \
                and not self._modal_open and QApplication.activeModalWidget() is None:
            self._dismiss()
        self._was_active = False
