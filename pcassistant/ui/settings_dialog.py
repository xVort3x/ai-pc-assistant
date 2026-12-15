"""Settings window: hotkey, startup, look, trusted sources, Ask AI (Gemini), file index."""
from __future__ import annotations

import os
from dataclasses import replace
from pathlib import Path

from PySide6.QtCore import QSize, Qt, QThread, QTimer, Signal
from PySide6.QtGui import QColor, QCursor, QFont, QGuiApplication, QKeySequence, QPalette, QStandardItem
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QFileDialog, QFormLayout, QGroupBox, QHBoxLayout,
                               QKeySequenceEdit, QLabel, QLineEdit, QPushButton, QScrollArea, QSpinBox,
                               QStackedWidget, QVBoxLayout, QWidget, QListWidget, QListWidgetItem, QAbstractItemView, QMessageBox)

from ..core.digup import default_index_dir, find_digup
from ..core.gemini import GeminiClient, GeminiError
from ..core.hotkeys import HotkeyError, normalize, parse_hotkey
from ..core.ownindex import OwnIndex
from ..core.settings import DEFAULT_MODEL, DEFAULT_THEME, TRUSTABLE_SOURCES, Settings, SettingsStore
from ..core.snippets import default_snippet_dicts, snippets_from
from ..core.shortcuts import KINDS, KIND_LABELS, shortcuts_from
from . import icons, theme

SOURCE_LABELS = {"app_launcher": "Installed applications", "recent_apps": "Recent apps", "pinned_apps": "Pinned items"}


def qt_to_spec(seq: QKeySequence) -> str:
    """Qt writes 'Ctrl+Alt+Space', 'Meta+X'; our parser calls Meta 'Win'."""
    text = seq.toString(QKeySequence.SequenceFormat.PortableText).split(",")[0]
    return text.replace("Meta", "Win")


class _ShortcutRow(QWidget):
    """One editable shortcut: what it opens, where that is, and the global hotkey."""

    PLACEHOLDER = {"app": r"App path, or a name like chrome",
                   "feature": "Feature id, e.g. calculator",
                   "url": "https://example.com",
                   "file": r"C:\Users\you\Documents"}

    def __init__(self, name: str = "", target: str = "", hotkey: str = "", kind: str = "app", parent=None):
        super().__init__(parent)
        self.name = QLineEdit(name); self.name.setPlaceholderText("Name"); self.name.setMinimumWidth(36)
        self.kind = QComboBox()
        for k in KINDS:
            self.kind.addItem(KIND_LABELS[k], k)
        self.kind.setCurrentIndex(max(0, self.kind.findData(kind)))
        self.kind.setFixedWidth(92)
        self.kind.currentIndexChanged.connect(self._sync_placeholder)
        self.target = QLineEdit(target); self.target.setPlaceholderText(self.PLACEHOLDER.get(kind, ""))
        self.target.setMinimumWidth(36)
        self.keys = QKeySequenceEdit(QKeySequence(hotkey) if hotkey else QKeySequence())
        self.keys.setMaximumSequenceLength(1); self.keys.setToolTip("Global shortcut that opens this")
        self.keys.setFixedWidth(118)
        browse = QPushButton("…"); browse.setObjectName("secondary"); browse.setFixedWidth(30)
        browse.setToolTip("Choose a file or folder")
        browse.clicked.connect(self._browse)
        self.remove = QPushButton("×"); self.remove.setObjectName("iconbtn"); self.remove.setFixedWidth(28)
        self.remove.setToolTip("Remove this shortcut")
        row = QHBoxLayout(self); row.setContentsMargins(0, 0, 0, 0); row.setSpacing(6)
        row.addWidget(self.name, 2); row.addWidget(self.kind); row.addWidget(self.target, 3)
        row.addWidget(browse); row.addWidget(self.keys); row.addWidget(self.remove)

    def _sync_placeholder(self):
        self.target.setPlaceholderText(self.PLACEHOLDER.get(self.kind.currentData(), ""))

    def _browse(self):
        if self.kind.currentData() in ("feature", "url"):
            return                            # neither is a file on disk
        if self.kind.currentData() == "file":
            path = QFileDialog.getExistingDirectory(self, "Choose a folder")
        else:
            path, _ = QFileDialog.getOpenFileName(self, "Choose an app", "",
                                                  "Programs (*.exe *.lnk *.bat *.cmd);;All files (*.*)")
        if not path:
            return
        self.target.setText(path)
        if not self.name.text().strip():
            self.name.setText(os.path.splitext(os.path.basename(path))[0])

    def data(self) -> dict:
        spec = qt_to_spec(self.keys.keySequence()).strip()
        out = {"name": self.name.text().strip(), "target": self.target.text().strip(), "hotkey": spec}
        kind = self.kind.currentData() or "app"
        if kind != "app":                       # an app shortcut is the default shape
            out["kind"] = kind
        return out


class _SnippetRow(QWidget):
    """One editable snippet: trigger, replacement text and a short label."""

    def __init__(self, trigger: str = "", value: str = "", label: str = "", parent=None):
        super().__init__(parent)
        self.trigger = QLineEdit(trigger); self.trigger.setPlaceholderText(";eml")
        self.trigger.setFixedWidth(96); self.trigger.setMaxLength(24)
        self.value = QLineEdit(value); self.value.setPlaceholderText("Text to insert")
        self.value.setMinimumWidth(36)
        self.label = QLineEdit(label); self.label.setPlaceholderText("Label"); self.label.setFixedWidth(96)
        self.remove = QPushButton("×"); self.remove.setObjectName("iconbtn"); self.remove.setFixedWidth(28)
        self.remove.setToolTip("Remove this snippet")
        row = QHBoxLayout(self); row.setContentsMargins(0, 0, 0, 0); row.setSpacing(6)
        row.addWidget(self.trigger); row.addWidget(self.value, 1); row.addWidget(self.label); row.addWidget(self.remove)

    def data(self) -> dict:
        return {"trigger": self.trigger.text().strip(), "value": self.value.text(),
                "label": self.label.text().strip()}


class _TriggerRow(QWidget):
    """One editable !trigger pattern: !pattern and associated target."""

    def __init__(self, pattern: str = "", target: str = "", name: str = "", parent=None):
        super().__init__(parent)
        self.pattern = QLineEdit(pattern); self.pattern.setPlaceholderText("!t")
        self.pattern.setFixedWidth(88); self.pattern.setMaxLength(32)
        self.target = QLineEdit(target); self.target.setPlaceholderText("terminal or chrome")
        self.target.setMinimumWidth(56)
        self.name = QLineEdit(name); self.name.setPlaceholderText("Terminal")
        self.name.setFixedWidth(100)
        self.remove = QPushButton("×"); self.remove.setObjectName("iconbtn"); self.remove.setFixedWidth(28)
        self.remove.setToolTip("Remove this trigger pattern")
        row = QHBoxLayout(self); row.setContentsMargins(0, 0, 0, 0); row.setSpacing(6)
        row.addWidget(self.pattern, 0); row.addWidget(self.target, 1)
        row.addWidget(self.name); row.addWidget(self.remove)

    def data(self) -> dict:
        return {"pattern": self.pattern.text().strip(), "target": self.target.text().strip(),
                "name": self.name.text().strip()}


class _RebuildWorker(QThread):
    """Runs the own index rebuild on a background thread."""
    finished = Signal(int, str)  # count, message
    progress = Signal(str)

    def __init__(self, plugin, folders: list[str]):
        super().__init__()
        self.plugin = plugin
        self.folders = folders

    def run(self):
        try:
            self.progress.emit("Clearing walk timestamps...")
            if self.plugin:
                self.plugin.on_reindex()

            total = 0
            for folder in self.folders:
                if not folder:
                    continue
                self.progress.emit("Walking " + folder + "...")
                try:
                    idx = OwnIndex()
                    total += idx.ensure(folder, ttl=0)  # force re-walk
                except Exception:
                    pass
            self.finished.emit(total, "Rebuilt -- " + "{:,}".format(total) + " files indexed")
        except Exception as e:
            self.finished.emit(0, "Rebuild failed: " + str(e))


class SettingsDialog(QDialog):
    def __init__(self, store: SettingsStore, parent=None, *, test_ai=None, file_plugin=None, page: str = ""):
        super().__init__(parent)
        self.store, self._test_ai, self.file_plugin = store, test_ai, file_plugin
        self._start_page = page          # the loop below reuses `page` for each page widget
        self.setWindowTitle("Settings"); self.setModal(True); self.setMinimumWidth(620)
        self.setMaximumWidth(700)
        self.setStyleSheet(theme.QSS)
        self._dark_palette()
        self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, True)
        self.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)
        s = store.value

        self.hotkey = QKeySequenceEdit(); self.hotkey.setMaximumSequenceLength(1)
        self.hotkey_text = QLineEdit(s.hotkey); self.hotkey_text.setPlaceholderText("e.g. Alt+Space or Ctrl+Alt+Space")
        self.hotkey.keySequenceChanged.connect(lambda seq: seq.count() and self.hotkey_text.setText(qt_to_spec(seq)))
        self.hotkey_msg = QLabel(""); self.hotkey_msg.setObjectName("muted"); self.hotkey_msg.setWordWrap(True)
        self.login = QCheckBox("Start with Windows"); self.login.setChecked(s.run_at_login)
        self.sounds = QCheckBox("Play subtle sounds"); self.sounds.setChecked(s.sounds_enabled)
        self.sounds.setToolTip("Quiet cues for opening, closing, copying, launching and errors.")
        self.motion = QCheckBox("Play animations"); self.motion.setChecked(s.animations_enabled)
        self.motion.setToolTip("Panel slides, staggered rows and fading toasts. Turn off for a snappier, calmer feel.")
        self.compact = QCheckBox("Use the compact floating launcher")
        self.compact.setChecked(getattr(s, "compact_mode", True))
        self.compact.setToolTip("A small, content-sized window (Ctrl+Shift+M toggles it at any time).")
        self.monitor = QComboBox(); self.monitor.addItem("Screen with the mouse", "cursor"); self.monitor.addItem("Primary screen", "primary")
        self.monitor.setCurrentIndex(0 if s.monitor == "cursor" else 1)
        self.preview_engine = QComboBox()
        self.preview_engine.addItem("Built-in preview window (recommended)", "auto")
        self.preview_engine.addItem("Quick Look app (when installed)", "quicklook")
        self.preview_engine.setCurrentIndex({"auto": 0, "webengine": 0, "quicklook": 1}.get(s.preview_backend, 0))
        self.preview_engine.setToolTip("Ctrl+Q opens a small preview window that shows images, PDFs, documents and "
                                     "folders, and plays video and audio. It always works. The Quick Look app is the "
                                     "separate preview tool for Windows, used only if you pick it and it is running.")
        self.theme = QComboBox()
        for group, entries in theme.THEME_GROUPS.items():
            head = QStandardItem(group)
            head.setEnabled(False)                      # a label, not a choice
            head.setFlags(Qt.ItemFlag.NoItemFlags)
            self.theme.model().appendRow(head)
            for theme_id, label in entries:
                self.theme.addItem("     " + label, theme_id)
        self.theme.setCurrentIndex(max(0, self.theme.findData(s.theme)))
        self.theme.setToolTip("Dark and light themes. The launcher recolours immediately on Save.")

        g1 = QGroupBox("General"); f1 = QFormLayout(g1)
        row = QHBoxLayout(); row.addWidget(self.hotkey_text, 1); row.addWidget(self.hotkey)
        f1.addRow("Hotkey", row); f1.addRow("", self.hotkey_msg); f1.addRow("", self.login)
        self.currency = QLineEdit(s.home_currency); self.currency.setMaxLength(3); self.currency.setPlaceholderText("KES")
        self.currency.setToolTip("Bare amounts like “100 usd” convert into this currency.")
        f1.addRow("Open on", self.monitor); f1.addRow("Home currency", self.currency)
        f1.addRow("Preview files with", self.preview_engine)
        self.clip_hotkey = QKeySequenceEdit(); self.clip_hotkey.setMaximumSequenceLength(1)
        self.clip_hotkey_text = QLineEdit(s.clipboard_hotkey); self.clip_hotkey_text.setPlaceholderText("e.g. Alt+V")
        self.clip_hotkey.keySequenceChanged.connect(
            lambda seq: seq.count() and self.clip_hotkey_text.setText(qt_to_spec(seq)))
        self.clip_hotkey_text.setToolTip("Summons the launcher directly on clipboard history.")
        crow = QHBoxLayout(); crow.addWidget(self.clip_hotkey_text, 1); crow.addWidget(self.clip_hotkey)
        f1.addRow("Clipboard hotkey", crow)
        self.notes_hotkey = QKeySequenceEdit(); self.notes_hotkey.setMaximumSequenceLength(1)
        self.notes_hotkey_text = QLineEdit(s.notes_hotkey); self.notes_hotkey_text.setPlaceholderText("e.g. Ctrl+Shift+N")
        self.notes_hotkey.keySequenceChanged.connect(
            lambda seq: seq.count() and self.notes_hotkey_text.setText(qt_to_spec(seq)))
        self.notes_hotkey_text.setToolTip("Opens a blank note you can type in straight away.")
        nrow = QHBoxLayout(); nrow.addWidget(self.notes_hotkey_text, 1); nrow.addWidget(self.notes_hotkey)
        f1.addRow("Quick note hotkey", nrow)
        self.notes_float = QCheckBox("Keep the Notes window on top")
        self.notes_float.setChecked(getattr(s, "notes_float", True))
        self.notes_float.setToolTip("The Notes window floats above the app you are working in. "
                                    "You can also pin it from the window itself.")
        self.notes_encrypt = QCheckBox("Encrypt notes at rest (DPAPI)")
        self.notes_encrypt.setChecked(getattr(s, "notes_encrypt", True))
        self.notes_encrypt.setToolTip("The title and body of every note are encrypted before they are written to the "
                                      "notes database — the same mechanism the Gemini key uses. Notes are never sent anywhere.")
        f1.addRow("", self.notes_encrypt)

        # ---- app shortcuts -------------------------------------------------
        g5 = QGroupBox("App shortcuts  (open an app without the launcher)"); l5 = QVBoxLayout(g5)
        self.shortcut_rows_box = QVBoxLayout(); self.shortcut_rows_box.setSpacing(6)
        self.shortcut_rows: list[_ShortcutRow] = []
        l5.addLayout(self.shortcut_rows_box)
        add_shortcut = QPushButton("Add shortcut"); add_shortcut.setObjectName("secondary")
        add_shortcut.clicked.connect(lambda: self._add_shortcut())
        l5.addWidget(add_shortcut, 0, Qt.AlignmentFlag.AlignLeft)
        self.shortcut_msg = QLabel(""); self.shortcut_msg.setObjectName("muted"); self.shortcut_msg.setWordWrap(True)
        l5.addWidget(self.shortcut_msg)
        for raw in shortcuts_from(s.app_shortcuts):
            self._add_shortcut(raw.name, raw.target, raw.hotkey, raw.kind)
        if not self.shortcut_rows:
            hint5 = QLabel("Pick an app, one of the launcher's own features, a web address or a folder, "
                           "and a global hotkey — it opens instantly, the launcher stays closed.")
            hint5.setObjectName("muted"); hint5.setWordWrap(True); l5.addWidget(hint5)
            self._shortcut_hint = hint5

        # ---- !trigger patterns -------------------------------------------
        g_trig = QGroupBox("!trigger patterns  (type !pattern + Enter to launch)"); l_trig = QVBoxLayout(g_trig)
        self.trigger_rows_box = QVBoxLayout(); self.trigger_rows_box.setSpacing(6)
        self.trigger_rows: list[_TriggerRow] = []
        l_trig.addLayout(self.trigger_rows_box)
        add_trigger = QPushButton("Add trigger"); add_trigger.setObjectName("secondary")
        add_trigger.clicked.connect(lambda: self._add_trigger())
        l_trig.addWidget(add_trigger, 0, Qt.AlignmentFlag.AlignLeft)
        self.trigger_msg = QLabel(""); self.trigger_msg.setObjectName("muted"); self.trigger_msg.setWordWrap(True)
        l_trig.addWidget(self.trigger_msg)
        for pattern, spec in s.trigger_patterns.items():
            spec = spec if isinstance(spec, dict) else {}
            self._add_trigger(pattern, str(spec.get("target", "")), str(spec.get("name", "")))
        if not self.trigger_rows:
            hint_trig = QLabel("Type !t for the terminal, !s for Spotify, then Enter. The target can be an app "
                               "name, one of the launcher's features, a web address, or a folder; {} in a web "
                               "address takes whatever you type after the pattern.")
            hint_trig.setObjectName("muted"); hint_trig.setWordWrap(True); l_trig.addWidget(hint_trig)
            self._trigger_hint = hint_trig

        # ---- snippets ------------------------------------------------------
        g6 = QGroupBox("Text snippets"); l6 = QVBoxLayout(g6)
        self.snippet_rows_box = QVBoxLayout(); self.snippet_rows_box.setSpacing(6)
        self.snippet_rows: list[_SnippetRow] = []
        l6.addLayout(self.snippet_rows_box)
        srow = QHBoxLayout()
        add_snippet = QPushButton("Add snippet"); add_snippet.setObjectName("secondary")
        add_snippet.clicked.connect(lambda: self._add_snippet())
        reset_snippets = QPushButton("Restore defaults"); reset_snippets.setObjectName("secondary")
        reset_snippets.clicked.connect(self._reset_snippets)
        srow.addWidget(add_snippet); srow.addWidget(reset_snippets); srow.addStretch()
        l6.addLayout(srow)
        self.expand_global = QCheckBox("Expand snippets in every app, not just the launcher")
        self.expand_global.setChecked(s.expand_snippets_globally)
        self.expand_global.setToolTip("Type a trigger such as ;eml anywhere and it is replaced with its value.")
        l6.addWidget(self.expand_global)
        hint6 = QLabel("In the launcher, type a trigger and press Space or Tab. {date} and {time} fill themselves in.")
        hint6.setObjectName("muted"); hint6.setWordWrap(True); l6.addWidget(hint6)
        for raw in snippets_from(s.snippets):
            self._add_snippet(raw.trigger, raw.value, raw.label)

        g2 = QGroupBox("Trusted sources  (open instantly, no confirmation)"); l2 = QVBoxLayout(g2)
        self.sources = {}
        for sid in TRUSTABLE_SOURCES:
            c = QCheckBox(SOURCE_LABELS[sid]); c.setChecked(sid in s.trusted_sources); self.sources[sid] = c; l2.addWidget(c)
        note = QLabel("Files and programs found by search always follow the normal rules: executables ask first."); note.setObjectName("muted"); note.setWordWrap(True); l2.addWidget(note)

        g3 = QGroupBox("Ask AI (Gemini)"); f3 = QFormLayout(g3)
        self.ai_on = QCheckBox("Show “Ask Gemini” for questions"); self.ai_on.setChecked(s.ask_ai_enabled)
        self.key = QLineEdit(); self.key.setEchoMode(QLineEdit.EchoMode.Password)
        have = bool(store.api_key())
        self.key.setPlaceholderText("Saved. Leave blank to keep it" if have else "Paste your Gemini API key")
        self.model = QLineEdit(s.gemini_model)
        self.test_btn = QPushButton("Test"); self.test_btn.setObjectName("secondary"); self.test_btn.clicked.connect(self._test)
        self.ai_msg = QLabel(""); self.ai_msg.setObjectName("muted"); self.ai_msg.setWordWrap(True)
        kr = QHBoxLayout(); kr.addWidget(self.key, 1); kr.addWidget(self.test_btn)
        f3.addRow("", self.ai_on); f3.addRow("API key", kr); f3.addRow("Model", self.model); f3.addRow("", self.ai_msg)
        hint = QLabel("A question is only sent when you press Enter on the Ask row."); hint.setObjectName("muted"); hint.setWordWrap(True); f3.addRow("", hint)
        self.clip_limit = QSpinBox(); self.clip_limit.setRange(10, 500)
        self.clip_limit.setValue(max(10, int(getattr(s, "clipboard_limit", 150))))
        self.clip_sens = QLineEdit(); self.clip_sens.setText(" ".join(getattr(s, "clipboard_sensitive", []) or []))
        self.clip_excl = QLineEdit(); self.clip_excl.setText(" ".join(getattr(s, "clipboard_exclude", []) or []))
        f3.addRow("Clipboard retention (max items)", self.clip_limit)
        f3.addRow("Clipboard sensitive substrings (space separated)", self.clip_sens)
        f3.addRow("Clipboard excluded substrings (space separated)", self.clip_excl)
        tk = QLineEdit(); tk.setEchoMode(QLineEdit.EchoMode.Password)
        have_t = bool(store.translate_key())
        tk.setPlaceholderText("Saved. Leave blank to keep it" if have_t else "Optional: a Cloud Translation API key (lifts the free endpoint's limits)")
        self.tkey = tk
        f3.addRow("Google Translate key (optional)", tk)

        # ---- Search page (the rebuilt own-index control surface) ----------
        g4 = QGroupBox("File search"); l4 = QVBoxLayout(g4); l4.setSpacing(10)
        
        # Everything toggle + status (kept from before)
        self.ev_on = QCheckBox("Search with Everything (fastest)"); self.ev_on.setChecked(s.everything_enabled)
        self.ev_on.setToolTip("Everything's live index covers your whole PC. The launcher talks to it "
                              "directly -- no es.exe download and no console windows.")
        l4.addWidget(self.ev_on)
        
        self.ev_status = QLabel(""); self.ev_status.setObjectName("muted"); self.ev_status.setWordWrap(True)
        l4.addWidget(self.ev_status)

        # DigUp: search inside files by meaning ("dig: ..." in the launcher)
        self.digup_on = QCheckBox("Search inside files with DigUp (type dig: in the launcher)")
        self.digup_on.setChecked(s.digup_enabled)
        self.digup_on.setToolTip("DigUp indexes the text and pictures inside the folders you pick in DigUp "
                                 "itself, on this computer only. In the launcher, dig: the clause about "
                                 "pets in the lease finds the file by what's in it. Nothing starts until "
                                 "you type dig:.")
        l4.addWidget(self.digup_on)
        digup_form = QFormLayout()
        self.digup_path_edit = QLineEdit(s.digup_path)
        self.digup_path_edit.setPlaceholderText("Blank = auto-detect")
        digup_form.addRow("DigUp helper (digup.exe)", self.digup_path_edit)
        self.digup_folders_edit = QLineEdit("; ".join(s.digup_folders))
        self.digup_folders_edit.setPlaceholderText("Blank = the folders chosen inside DigUp")
        digup_form.addRow("DigUp folders (; separated)", self.digup_folders_edit)
        l4.addLayout(digup_form)
        self.digup_status = QLabel(""); self.digup_status.setObjectName("muted"); self.digup_status.setWordWrap(True)
        l4.addWidget(self.digup_status)

        # ---- Own index live stats ----
        stats_box = QGroupBox("Own index"); sl = QFormLayout(stats_box)
        self.own_count = QLabel(""); self.own_count.setObjectName("muted")
        self.own_size = QLabel(""); self.own_size.setObjectName("muted")
        self.own_roots = QLabel(""); self.own_roots.setObjectName("muted"); self.own_roots.setWordWrap(True)
        self.own_limits = QLabel("60,000 files per root, depth 8, 30 s TTL; skips: node_modules, .git, AppData, $recycle.bin"); self.own_limits.setObjectName("muted"); self.own_limits.setWordWrap(True)
        sl.addRow("Files indexed", self.own_count)
        sl.addRow("DB size", self.own_size)
        sl.addRow("Roots walked", self.own_roots)
        sl.addRow("Walk limits", self.own_limits)
        l4.addWidget(stats_box)
        
        # ---- Rebuild button ----
        self.rebuild_btn = QPushButton("Rebuild index"); self.rebuild_btn.setObjectName("primary")
        self.rebuild_btn.clicked.connect(self._rebuild_own_index)
        self.rebuild_msg = QLabel(""); self.rebuild_msg.setObjectName("muted"); self.rebuild_msg.setWordWrap(True)
        rb = QHBoxLayout(); rb.addWidget(self.rebuild_btn); rb.addWidget(self.rebuild_msg); rb.addStretch()
        l4.addLayout(rb)
        
        # ---- Extra folders list ----
        folders_box = QGroupBox("Include these folders"); fl = QVBoxLayout(folders_box)
        self.folders_list = QListWidget(); self.folders_list.setMaximumHeight(160)
        self.folders_list.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        for folder in s.own_index_folders:
            self.folders_list.addItem(folder)
        fl.addWidget(self.folders_list)
        frow = QHBoxLayout()
        add_folder = QPushButton("Add folder..."); add_folder.setObjectName("secondary"); add_folder.clicked.connect(self._add_own_folder)
        remove_folder = QPushButton("Remove selected"); remove_folder.setObjectName("secondary"); remove_folder.clicked.connect(self._remove_own_folder)
        frow.addWidget(add_folder); frow.addWidget(remove_folder); frow.addStretch()
        fl.addLayout(frow)
        l4.addWidget(folders_box)

        excl_box = QGroupBox("Never index these paths"); xl = QVBoxLayout(excl_box)
        self.excl_edit = QLineEdit("; ".join(getattr(s, "index_exclusions", []) or []))
        self.excl_edit.setPlaceholderText(r"One fragment per entry, ; separated, e.g. C:\Dropbox\cache; node_modules")
        self.reset_btn = QPushButton("Reset search learning"); self.reset_btn.setObjectName("secondary")
        self.reset_btn.setToolTip("Forget which files you opened, so ranking is plain relevance again")
        self.reset_btn.clicked.connect(self._reset_learning)
        self.reset_msg = QLabel(""); self.reset_msg.setObjectName("muted")
        xr = QHBoxLayout(); xr.addWidget(self.reset_btn); xr.addWidget(self.reset_msg); xr.addStretch()
        xl.addWidget(self.excl_edit); xl.addLayout(xr)
        l4.addWidget(excl_box)
        
        self._refresh_own_index_stats()
        note = QLabel("Your own index answers first; Everything, Raycast's recent files and Windows Search take over when it can't. Nothing leaves this PC.")
        note.setObjectName("muted"); note.setWordWrap(True)
        l4.addWidget(note)
        self._refresh_index_status()

        # ---- sync -----------------------------------------------------------
        g7 = QGroupBox("Sync snippets"); l7 = QVBoxLayout(g7)
        self.sync_msg = QLabel("Keep your snippets on another machine: "
                               "export them to a file in a synced folder, or to a private GitHub gist. "
                               "Notes stay on this PC, in their own encrypted database.")
        self.sync_msg.setObjectName("muted"); self.sync_msg.setWordWrap(True)
        l7.addWidget(self.sync_msg)

        row_file = QHBoxLayout()
        export_btn = QPushButton("Export to a file…"); export_btn.setObjectName("secondary")
        export_btn.clicked.connect(self._export_sync)
        import_btn = QPushButton("Import from a file…"); import_btn.setObjectName("secondary")
        import_btn.clicked.connect(self._import_sync)
        row_file.addWidget(export_btn); row_file.addWidget(import_btn); row_file.addStretch()
        l7.addLayout(row_file)

        self.gist_token = QLineEdit(s.gist_token); self.gist_token.setEchoMode(QLineEdit.EchoMode.Password)
        self.gist_token.setPlaceholderText("GitHub token (needs the 'gist' scope)")
        self.gist_id = QLineEdit(s.gist_id); self.gist_id.setPlaceholderText("Gist id (blank creates a new one)")
        self.gist_id.setFixedWidth(220)
        self.gist_msg = QLabel(""); self.gist_msg.setObjectName("muted"); self.gist_msg.setWordWrap(True)
        grow = QHBoxLayout(); grow.setSpacing(6)
        grow.addWidget(QLabel("Token")); grow.addWidget(self.gist_token, 1)
        grow.addWidget(QLabel("Gist")); grow.addWidget(self.gist_id)
        l7.addLayout(grow)
        grow2 = QHBoxLayout()
        push_btn = QPushButton("Push to gist"); push_btn.setObjectName("secondary")
        push_btn.clicked.connect(self._push_gist)
        pull_btn = QPushButton("Pull from gist"); pull_btn.setObjectName("secondary")
        pull_btn.clicked.connect(self._pull_gist)
        grow2.addWidget(push_btn); grow2.addWidget(pull_btn); grow2.addStretch()
        l7.addLayout(grow2)
        l7.addWidget(self.gist_msg)

        self.save_btn = QPushButton("Save"); self.save_btn.setObjectName("primary"); self.save_btn.setDefault(True)
        cancel = QPushButton("Cancel"); cancel.setObjectName("secondary")
        self.save_btn.clicked.connect(self.accept); cancel.clicked.connect(self.reject)
        btns = QHBoxLayout(); btns.addStretch(); btns.addWidget(cancel); btns.addWidget(self.save_btn)
        # Appearance: the look-and-feel switches, pulled out of General
        g_app = QGroupBox("Appearance"); f_app = QFormLayout(g_app)
        f_app.addRow("Theme", self.theme)
        f_app.addRow("", self.compact); f_app.addRow("", self.motion); f_app.addRow("", self.sounds)
        f_app.addRow("", self.notes_float)

        # the sidebar: each page has an id so `open_feature("triggers")` can land on it
        pages = (("General", "general", (g1,)),
                 ("Appearance", "appearance", (g_app,)),
                 ("Search & index", "search", (g4,)),
                 ("AI", "ai", (g3,)),
                 ("Privacy", "privacy", (g2,)),
                 ("Triggers", "triggers", (g_trig, g5)),
                 ("Snippets", "snippets", (g6,)),
                 ("Advanced", "advanced", (g7,)))
        glyphs = {"general": "gear", "appearance": "sparkle", "search": "search", "ai": "bolt",
                  "privacy": "shield", "triggers": "command", "snippets": "snippet", "advanced": "list"}
        side = QWidget(); side.setFixedWidth(168)
        side.setStyleSheet("QWidget#settingsside{background:rgba(255,255,255,0.03);}")
        side.setObjectName("settingsside")
        sl = QVBoxLayout(side); sl.setContentsMargins(12, 16, 12, 12); sl.setSpacing(3)
        head = QHBoxLayout(); head.setSpacing(9)
        logo = QLabel(); logo.setPixmap(icons.glyph("mark", 26, theme.ACCENT))
        title = QLabel("Settings"); title.setStyleSheet("font-size:15px;font-weight:700;")
        head.addWidget(logo); head.addWidget(title); head.addStretch()
        sl.addLayout(head); sl.addSpacing(10)
        self.stack = QStackedWidget()
        self._side_btns: list[QPushButton] = []
        self._page_ids: list[str] = []
        for index, (name, page_id, groups) in enumerate(pages):
            btn = QPushButton("  " + name); btn.setCheckable(True); btn.setFlat(True)
            btn.setIcon(icons.glyph(glyphs[page_id], 15, theme.MUTED)); btn.setIconSize(QSize(15, 15))
            btn.setCursor(Qt.CursorShape.PointingHandCursor); btn.setFixedHeight(34)
            btn.setStyleSheet(
                f"QPushButton{{text-align:left;padding:0 10px;border:none;border-radius:8px;"
                f"color:{theme.TEXT};font-size:13px;background:transparent;}}"
                "QPushButton:hover{background:rgba(255,255,255,0.06);}"
                "QPushButton:checked{background:rgba(232,232,232,0.14);font-weight:600;}")
            btn.clicked.connect(lambda _c=False, i=index: self._show_page(i))
            self._side_btns.append(btn); sl.addWidget(btn)
            self._page_ids.append(page_id)
            page = QWidget(); pl = QVBoxLayout(page); pl.setContentsMargins(22, 18, 22, 12); pl.setSpacing(12)
            heading = QLabel(name); heading.setStyleSheet("font-size:18px;font-weight:700;")
            head_font = heading.font()                 # large text tracks tighter (Apple §15)
            head_font.setLetterSpacing(QFont.SpacingType.PercentageSpacing, 97.0)
            heading.setFont(head_font)
            pl.addWidget(heading)
            for w in groups:
                pl.addWidget(w)
            pl.addStretch()
            scroll = QScrollArea(); scroll.setWidgetResizable(True); scroll.setWidget(page)
            scroll.setFrameShape(QScrollArea.Shape.NoFrame)
            scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            scroll.setStyleSheet("QScrollArea, QScrollArea > QWidget > QWidget { background: transparent; }")
            self.stack.addWidget(scroll)
        sl.addStretch()
        tagline = QLabel("Search. Launch. Do."); tagline.setObjectName("muted")
        sl.addWidget(tagline)
        self._show_page(self._page_ids.index(self._start_page) if self._start_page in self._page_ids else 0)

        btns.setContentsMargins(22, 8, 22, 14)
        right = QVBoxLayout(); right.setContentsMargins(0, 0, 0, 0); right.setSpacing(0)
        right.addWidget(self.stack, 1); right.addLayout(btns)
        lay = QHBoxLayout(self); lay.setContentsMargins(0, 0, 0, 0); lay.setSpacing(0)
        lay.addWidget(side); lay.addLayout(right, 1)
        # The content column is narrow (dialog − sidebar); let long-labelled rows wrap
        # their field onto its own line instead of pushing it past the right edge.
        # Labels sit right-aligned against their fields (proximity = relationship),
        # with deliberate row rhythm; group titles track slightly tighter.
        for form in self.findChildren(QFormLayout):
            form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
            form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
            form.setLabelAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignTop)
            form.setVerticalSpacing(10)
            form.setHorizontalSpacing(14)
        for group in self.findChildren(QGroupBox):
            group_font = group.font()
            group_font.setLetterSpacing(QFont.SpacingType.PercentageSpacing, 98.0)
            group.setFont(group_font)
        self._scroll, self._body = self.stack, self.stack

    def _show_page(self, index: int) -> None:
        self.stack.setCurrentIndex(index)
        for i, btn in enumerate(self._side_btns):
            btn.setChecked(i == index)

    # ---- editable rows
    def _dark_palette(self):
        """Give Qt's own controls (checkbox ticks, popup arrows) a dark palette too."""
        pal = self.palette()
        pal.setColor(QPalette.ColorRole.Window, QColor(theme.BG))
        pal.setColor(QPalette.ColorRole.Base, QColor(theme.SURFACE))
        pal.setColor(QPalette.ColorRole.AlternateBase, QColor(theme.SURFACE_2))
        pal.setColor(QPalette.ColorRole.Text, QColor(theme.TEXT))
        pal.setColor(QPalette.ColorRole.WindowText, QColor(theme.TEXT))
        pal.setColor(QPalette.ColorRole.Button, QColor(theme.SURFACE_2))
        pal.setColor(QPalette.ColorRole.ButtonText, QColor(theme.TEXT))
        pal.setColor(QPalette.ColorRole.Highlight, QColor(theme.SELECT))
        pal.setColor(QPalette.ColorRole.HighlightedText, QColor(theme.TEXT))
        pal.setColor(QPalette.ColorRole.ToolTipBase, QColor(theme.PANEL_TOP))
        pal.setColor(QPalette.ColorRole.ToolTipText, QColor(theme.TEXT))
        self.setPalette(pal)

    def _add_shortcut(self, name: str = "", target: str = "", hotkey: str = "", kind: str = "app"):
        row = _ShortcutRow(name, target, hotkey, kind)
        row.remove.clicked.connect(lambda: self._remove_shortcut(row))
        self.shortcut_rows.append(row)
        self.shortcut_rows_box.addWidget(row)
        hint = getattr(self, "_shortcut_hint", None)
        if hint is not None:
            hint.hide()
        return row

    def _remove_shortcut(self, row):
        if row in self.shortcut_rows:
            self.shortcut_rows.remove(row)
        row.setParent(None); row.deleteLater()

    def _add_snippet(self, trigger: str = "", value: str = "", label: str = ""):
        row = _SnippetRow(trigger, value, label)
        row.remove.clicked.connect(lambda: self._remove_snippet(row))
        self.snippet_rows.append(row)
        self.snippet_rows_box.addWidget(row)
        return row

    def _remove_snippet(self, row):
        if row in self.snippet_rows:
            self.snippet_rows.remove(row)
        row.setParent(None); row.deleteLater()

    def _add_trigger(self, pattern: str = "", target: str = "", name: str = ""):
        row = _TriggerRow(pattern, target, name)
        row.remove.clicked.connect(lambda: self._remove_trigger(row))
        self.trigger_rows.append(row)
        self.trigger_rows_box.addWidget(row)
        hint = getattr(self, "_trigger_hint", None)
        if hint is not None:
            hint.hide()

    def _remove_trigger(self, row):
        if row in self.trigger_rows:
            self.trigger_rows.remove(row)
        row.setParent(None); row.deleteLater()

    def _reset_snippets(self):
        for row in list(self.snippet_rows):
            self._remove_snippet(row)
        for raw in default_snippet_dicts():
            self._add_snippet(raw["trigger"], raw["value"], raw["label"])

    def _shortcut_data(self) -> list[dict]:
        return [r.data() for r in self.shortcut_rows if r.data()["target"].strip()]

    def fit_to_screen(self):
        """Size to the content but never taller than the screen, then centre on the screen under the mouse."""
        scr = QGuiApplication.screenAt(QCursor.pos()) or QGuiApplication.primaryScreen()
        avail = scr.availableGeometry()
        h = max(420, min(580, int(avail.height() * 0.88)))
        self.resize(640, h)
        self.move(avail.center().x() - self.width() // 2, avail.top() + (avail.height() - h) // 2)

    def showEvent(self, e):
        self.fit_to_screen()
        if self.store.value.animations_enabled:
            from .dialogs import _fade_in
            _fade_in(self, 150)
        super().showEvent(e)

    # ---- the sync helpers
    def _bundle_snippets(self) -> list[dict]:
        return [r.data() for r in self.snippet_rows if r.data()["trigger"]]

    def _refresh_own_index_stats(self):
        """Refresh the own-index live stats labels from the DB."""
        try:
            idx = OwnIndex()
            n = idx.count()
            sz = idx.db_size()
            roots = idx.walked_roots()
            self.own_count.setText(str(n) if n >= 0 else "err")
            self.own_size.setText(str(sz) if sz >= 0 else "err")
            self.own_roots.setText(", ".join(roots) if roots else "(none yet)")
        except Exception:
            self.own_count.setText("err")
            self.own_size.setText("err")
            self.own_roots.setText("err")

    def _rebuild_own_index(self):
        """Run on_reindex + re-walk owned folders on a background thread."""
        self.rebuild_btn.setEnabled(False)
        self.rebuild_msg.setText("Running…")
        folders = [self.folders_list.item(i).text() for i in range(self.folders_list.count())]
        w = _RebuildWorker(self.file_plugin, folders)
        w.finished.connect(self._rebuild_done)
        w.progress.connect(self.rebuild_msg.setText)
        w.start()

    def _rebuild_done(self, count, msg):
        """Called when the rebuild thread finishes."""
        self.rebuild_btn.setEnabled(True)
        self.rebuild_msg.setText(msg)
        self._refresh_own_index_stats()

    def _reset_learning(self):
        """Forget the open counts that boost rows, keeping pins and recents."""
        from ..bootstrap import config_dir
        from ..core.state import StateStore
        StateStore(config_dir() / "state.json").reset_learning()
        self.reset_msg.setText("Done: ranking is plain relevance again.")

    def _add_own_folder(self):
        """Prompt for a folder path and add it to the list."""
        from PySide6.QtWidgets import QLineEdit, QDialogButtonBox, QVBoxLayout, QMessageBox
        d = QDialog(self); d.setWindowTitle("Add folder"); d.setFixedWidth(400)
        lay = QVBoxLayout(d)
        path = QLineEdit(); path.setPlaceholderText("C:/Users/… or leave blank")
        btns = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        btns.accepted.connect(lambda: self._add_folder_commit(path.text(), d))
        btns.rejected.connect(d.reject)
        lay.addWidget(path); lay.addWidget(btns)
        d.exec_()

    def _add_folder_commit(self, text, dlg):
        """Commit a new folder path to SettingsStore and the list."""
        t = text.strip()
        if not t:
            return
        # add to settings store
        s = self.store.value
        if t not in s.own_index_folders:
            s.own_index_folders.append(t)
            self.store.value = s
        # add to list
        self.folders_list.addItem(t)
        dlg.accept()

    def _remove_own_folder(self):
        """Remove the selected folder from the list and store."""
        sel = self.folders_list.currentRow()
        if sel < 0:
            return
        t = self.folders_list.takeItem(sel).text()
        s = self.store.value
        s.own_index_folders = [f for f in s.own_index_folders if f != t]
        self.store.value = s

    def _export_sync(self):
        """Write the snippets to a JSON file the user picks."""
        from PySide6.QtWidgets import QFileDialog
        from ..core import sync

        path, _ = QFileDialog.getSaveFileName(self, "Export snippets", "pcassistant-snippets.json",
                                              "JSON (*.json);;All files (*.*)")
        if not path:
            return
        result = sync.export_to_file(Path(path), self._bundle_snippets())
        self.sync_msg.setText(result.message)

    def _import_sync(self):
        """Read a bundle and put the snippets into the editor."""
        from PySide6.QtWidgets import QFileDialog
        from ..core import sync

        path, _ = QFileDialog.getOpenFileName(self, "Import snippets", "",
                                              "JSON (*.json);;All files (*.*)")
        if not path:
            return
        snippets, error = sync.import_from_file(Path(path))
        if error:
            self.sync_msg.setText(error)
            return
        for raw in snippets:
            if isinstance(raw, dict) and raw.get("trigger"):
                self._add_snippet(str(raw.get("trigger", "")), str(raw.get("value", "")),
                                  str(raw.get("label", "")))
        self.sync_msg.setText(f"Imported {len(snippets)} snippets. Save to keep them.")

    def _push_gist(self):
        """Send the snippets to a private GitHub gist."""
        from ..core import sync

        token = self.gist_token.text().strip()
        result = sync.push_gist(token, self.gist_id.text().strip(), self._bundle_snippets())
        self.gist_msg.setText(result.message)
        if result.ok and result.gist_id:
            self.gist_id.setText(result.gist_id)

    def _pull_gist(self):
        """Fetch the snippets from a gist."""
        from ..core import sync

        token = self.gist_token.text().strip()
        gist_id = self.gist_id.text().strip()
        snippets, error = sync.pull_gist(token, gist_id)
        if error:
            self.gist_msg.setText(error)
            return
        for raw in snippets:
            if isinstance(raw, dict) and raw.get("trigger"):
                self._add_snippet(str(raw.get("trigger", "")), str(raw.get("value", "")),
                                  str(raw.get("label", "")))
        self.gist_msg.setText(f"Pulled {len(snippets)} snippets. Save to keep them.")

    # ---- validation / result
    def accept(self):
        try:
            self.normalized_hotkey = normalize(self.hotkey_text.text().strip()); parse_hotkey(self.normalized_hotkey)
        except HotkeyError as e:
            self.hotkey_msg.setText(f"⚠ {e}"); self.hotkey_msg.setStyleSheet("color:#ff8f86;"); return
        try:
            self.normalized_clip_hotkey = normalize(self.clip_hotkey_text.text().strip())
            parse_hotkey(self.normalized_clip_hotkey)
        except HotkeyError as e:
            self.hotkey_msg.setText(f"⚠ Clipboard hotkey: {e}"); self.hotkey_msg.setStyleSheet("color:#ff8f86;"); return
        self.hotkey_msg.setText(""); self.hotkey_msg.setStyleSheet("")

        used = {self.normalized_hotkey.casefold(): "the launcher",
                self.normalized_clip_hotkey.casefold(): "clipboard history"}
        for data in self._shortcut_data():
            if not data["hotkey"]:
                self.shortcut_msg.setText(f"⚠ Choose a hotkey for {data['name'] or data['target']}.")
                self.shortcut_msg.setStyleSheet("color:#ff8f86;"); return
            key = data["hotkey"].casefold()
            if key in used:
                self.shortcut_msg.setText(f"⚠ {data['hotkey']} is already used by {used[key]}.")
                self.shortcut_msg.setStyleSheet("color:#ff8f86;"); return
            used[key] = data["name"] or "another shortcut"
        self.shortcut_msg.setText(""); self.shortcut_msg.setStyleSheet("")
        super().accept()

    def result_settings(self) -> Settings:
        """Settings as edited. The API key is stored on the store by apply(), never here."""
        return replace(self.store.value,
                       hotkey=getattr(self, "normalized_hotkey", self.hotkey_text.text().strip()),
                       clipboard_hotkey=getattr(self, "normalized_clip_hotkey",
                                                 self.clip_hotkey_text.text().strip() or "Alt+V"),
                       notes_hotkey=(self.notes_hotkey_text.text().strip() or "Ctrl+Shift+N"),
                       run_at_login=self.login.isChecked(),
                       monitor=self.monitor.currentData(),
                        theme=self.theme.currentData() or DEFAULT_THEME,
                       home_currency=(self.currency.text().strip().upper() if len(self.currency.text().strip()) == 3 else "KES"),
                       trusted_sources=[k for k, c in self.sources.items() if c.isChecked()],
                       ask_ai_enabled=self.ai_on.isChecked(), gemini_model=self.model.text().strip() or DEFAULT_MODEL,
                        clipboard_limit=self.clip_limit.value() if hasattr(self, "clip_limit") else 150,
                        clipboard_sensitive=self.clip_sens.text().strip().split() if hasattr(self, "clip_sens") else [],
                        clipboard_exclude=self.clip_excl.text().strip().split() if hasattr(self, "clip_excl") else [],
                        index_exclusions=[x.strip() for x in self.excl_edit.text().split(";") if x.strip()]
                        if hasattr(self, "excl_edit") else list(self.store.value.index_exclusions),
                       everything_enabled=self.ev_on.isChecked(),
                       digup_enabled=self.digup_on.isChecked(),
                       digup_path=self.digup_path_edit.text().strip(),
                       digup_folders=[x.strip() for x in self.digup_folders_edit.text().split(";") if x.strip()],
                        sounds_enabled=self.sounds.isChecked(),
                       animations_enabled=self.motion.isChecked(), compact_mode=self.compact.isChecked(),
                       notes_float=self.notes_float.isChecked(),
                        notes_encrypt=self.notes_encrypt.isChecked(),
                       preview_backend=self.preview_engine.currentData() or "auto",
                       app_shortcuts=[d for d in self._shortcut_data() if d["hotkey"]],
                       snippets=[r.data() for r in self.snippet_rows if r.data()["trigger"]],
                       trigger_patterns={r.data()["pattern"]: {"target": r.data()["target"], "name": r.data()["name"]}
                                         for r in self.trigger_rows if r.data()["pattern"]},
                       gist_token=self.gist_token.text().strip(),
                       gist_id=self.gist_id.text().strip(),
                       expand_snippets_globally=self.expand_global.isChecked())

    def apply(self) -> Settings:
        new = self.result_settings()
        if self.key.text().strip():
            self.store.set_api_key(self.key.text())
            new = replace(new, gemini_key_enc=self.store.value.gemini_key_enc)
        if self.tkey.text().strip():
            self.store.set_translate_key(self.tkey.text())
            new = replace(new, translate_key_enc=self.store.value.translate_key_enc)
        self.store.update(new)
        return self.store.value

    # ---- tests
    def _test(self):
        key = self.key.text().strip() or self.store.api_key()
        if not key:
            self.ai_msg.setText("Paste a key first."); return
        self.test_btn.setEnabled(False); self.ai_msg.setText("Testing…"); self.repaint()
        try:
            client = self._test_ai(key, self.model.text().strip() or DEFAULT_MODEL) if self._test_ai else \
                GeminiClient(key, self.model.text().strip() or DEFAULT_MODEL)
            client.generate("Reply with the single word: ok")
            self.ai_msg.setText("✓ Gemini answered.")
        except GeminiError as e:
            self.ai_msg.setText(f"✗ {e}")
        finally:
            self.test_btn.setEnabled(True)

    def _refresh_index_status(self):
        if getattr(self, "file_plugin", None) is not None:
            try:
                ok, msg = self.file_plugin.status()
                self.ev_status.setText(("✓ " if ok else "⚠ ") + msg)
            except Exception:
                self.ev_status.setText("File search status is unavailable right now.")
        else:
            self.ev_status.setText("Your own index answers first; the other backends take over when it can't.")
        self._refresh_digup_status()

    def _refresh_digup_status(self):
        s = self.store.value
        if not self.digup_on.isChecked():
            self.digup_status.setText("⚠ DigUp search is off.")
            return
        exe = find_digup(self.digup_path_edit.text().strip())
        if not exe:
            self.digup_status.setText("⚠ DigUp isn't installed. Get it at digup.arahim.dev, pick your "
                                      "folders there once, then search inside files here with dig:")
            return
        idx_dir = Path(s.digup_index) if s.digup_index else default_index_dir()
        if not (idx_dir / "index.sqlite").is_file():
            self.digup_status.setText(f"⚠ DigUp found at {exe}, but nothing is indexed yet — open DigUp "
                                      "once and pick the folders to search.")
        else:
            self.digup_status.setText(f"✓ DigUp found at {exe}. Type dig: in the launcher to search "
                                      "inside your files.")
