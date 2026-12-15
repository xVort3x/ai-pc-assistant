"""Bundled Inter font registration.

Inter is shipped with the launcher (SIL Open Font License, see fonts/LICENSE.txt) so the UI
looks the same on machines that don't have it installed. Registration is idempotent and safe
to call before the first window is shown.
"""
from __future__ import annotations

from pathlib import Path

from PySide6.QtGui import QFont, QFontDatabase
from PySide6.QtWidgets import QApplication

FONT_DIR = Path(__file__).with_name("fonts")
FONT_FILE = FONT_DIR / "InterVariable.ttf"
FAMILY = "Inter Variable"       # the family name inside InterVariable.ttf

_registered = False


def ensure_registered() -> bool:
    """Register the bundled font once. Returns True when Inter is available."""
    global _registered
    if _registered:
        return FAMILY in QFontDatabase.families()
    _registered = True
    if not FONT_FILE.exists():
        return False
    try:
        font_id = QFontDatabase.addApplicationFont(str(FONT_FILE))
        if font_id < 0:
            return False
        families = QFontDatabase.applicationFontFamilies(font_id)
        if families and QApplication.instance() is not None:
            # Keep the default widget font in the same family; QSS uses the stack in theme.FONT.
            f = QApplication.instance().font()
            f.setFamilies([FAMILY, *[x for x in f.families() if x != FAMILY]])
            QApplication.instance().setFont(f)
        return bool(families)
    except Exception:
        return False


def ui_font(pixel_size: int = 14, weight: QFont.Weight = QFont.Weight.Normal) -> QFont:
    """A QFont that prefers the bundled Inter family, with the usual Windows fallbacks."""
    ensure_registered()
    f = QFont()
    f.setFamilies([FAMILY, "Inter", "Segoe UI Variable", "Segoe UI", "Arial"])
    f.setPixelSize(pixel_size)
    f.setWeight(weight)
    return f
