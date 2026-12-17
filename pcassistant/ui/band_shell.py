"""The Raycast-style continuous band: one dark strip that owns the search field.

``BandShell`` builds the leading mark, the hairline rule, the search field, the clear
button, the type/Files controls, and the trailing "Quick AI  Tab" pill. The launcher
keeps its old attribute names by aliasing the shell's children, so every existing
handler and test keeps working — only the look changes.
"""
from __future__ import annotations

from PySide6.QtCore import Qt, QSize
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QLineEdit, QPushButton, QWidget

from . import icons, theme

# Band geometry shared with LauncherWindow's chrome layout tests.
BAND_HEIGHT = theme.SPACE["6"] + theme.SPACE["5"]      # 32 + 24 = 56
BAND_PAD_X = theme.ROW_PAD_X
BAND_GAP = theme.SPACE["2"]


def qicon(name: str, color: str, size: int = 18) -> QIcon:
    return QIcon(icons.glyph(name, size, color))


class BandShell(QWidget):
    """One continuous search band. Children are aliased onto LauncherWindow."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("band")
        self.setFixedHeight(BAND_HEIGHT)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(BAND_PAD_X, 0, BAND_PAD_X, 0)
        lay.setSpacing(BAND_GAP)

        # leading mark + rule, as in the reference band
        self.mark = QLabel(); self.mark.setPixmap(icons.glyph("mark", 22, theme.ACCENT))
        self.sep = QFrame(); self.sep.setObjectName("searchsep")
        self.sep.setFixedWidth(theme.BORDER_WIDTH); self.sep.setFixedHeight(theme.SPACE["5"])

        # the search field itself
        self.edit = QLineEdit(); self.edit.setObjectName("search")
        self.hint = QLabel("", self.edit)
        self.hint.setStyleSheet(f"color:{theme.MUTED};font-size:19px;background:transparent;")
        self.hint.hide()

        # state chips (kept alive; hidden until a mode turns them on)
        self.chip = QPushButton(" Files  ×"); self.chip.setObjectName("chip")
        self.chip.setIcon(qicon("folder", theme.ACCENT, 14)); self.chip.setFixedHeight(26)
        self.chip.setCursor(Qt.CursorShape.PointingHandCursor); self.chip.hide()
        self.ai_chip = QPushButton(" Quick AI  ×"); self.ai_chip.setObjectName("chip")
        self.ai_chip.setIcon(qicon("sparkle", theme.ACCENT, 14)); self.ai_chip.setFixedHeight(26)
        self.ai_chip.setCursor(Qt.CursorShape.PointingHandCursor); self.ai_chip.hide()

        self.clear_btn = QPushButton(); self.clear_btn.setObjectName("iconbtn")
        self.clear_btn.setIcon(qicon("close", theme.MUTED, 15)); self.clear_btn.setIconSize(QSize(15, 15))
        self.clear_btn.setFixedSize(26, 26); self.clear_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.clear_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus); self.clear_btn.hide()

        # The All Types menu survives in the gear menu; this hidden stub keeps its
        # existing handlers and text-update code working without a visible pill.
        self.type_btn = QPushButton(" All Types  ⌄"); self.type_btn.setObjectName("filterpill")
        self.type_btn.hide()

        # Files toggle: the only control kept at the right edge of the band.
        self.mode_btn = QPushButton(); self.mode_btn.setObjectName("iconbtn")
        self.mode_btn.setIconSize(QSize(22, 22))
        self.mode_btn.setFixedSize(32, 32); self.mode_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.mode_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)

        # trailing Quick AI affordance, as in the screenshot (no Tab cap).
        self.quick_ai = QLabel("Quick AI"); self.quick_ai.setObjectName("quickai")
        self.quick_ai.setFocusPolicy(Qt.FocusPolicy.NoFocus)

        lay.addWidget(self.mark); lay.addWidget(self.sep)
        lay.addWidget(self.chip); lay.addWidget(self.ai_chip)
        lay.addWidget(self.edit, 1); lay.addWidget(self.clear_btn)
        lay.addWidget(self.mode_btn)
        lay.addWidget(self.quick_ai)
