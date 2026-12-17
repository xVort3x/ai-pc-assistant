"""Colours and stylesheet for the launcher's selectable themes.

Each theme is one palette: the QSS and custom-painted rows read the same values, so
changing theme never leaves one surface on the old colours.  Light palettes use
contrasting text on light backgrounds; dark palettes use light text on dark backgrounds.
"""
import re
from pathlib import Path

from ..core.settings import DEFAULT_THEME

CHECK_ICON = (Path(__file__).with_name("assets") / "check.svg").as_posix()
FONT = "Inter Variable, Inter, Segoe UI Variable, Segoe UI, Noto Sans, Arial"

# astryx-vocabulary scales (see docs/design/astryx-mapping.md). Static geometry, not per-theme.
BORDER_WIDTH = 1
RADIUS = {"inner": 6, "element": 8, "container": 12, "page": 16, "full": 999}
SPACE = {"0": 0, "1": 4, "2": 8, "3": 12, "4": 16, "5": 24, "6": 32, "8": 48}
TYPE = {"caption": 11, "label": 12, "body": 13, "title": 15, "heading": 17}
MOTION_MS = {"fast": 120, "base": 180, "slow": 260}

# Public semantic colour names -> theme globals set by apply_theme().
SEMANTIC = {
    "--color-background-body": "BG",
    "--color-background-surface": "SURFACE",
    "--color-background-card": "PANEL_TOP",
    "--color-background-muted": "SURFACE_2",
    "--color-text-primary": "TEXT",
    "--color-text-secondary": "MUTED",
    "--color-text-accent": "ACCENT",
    "--color-text-secondary-muted": "HEADER",
    "--color-border": "BORDER",
    "--color-border-emphasized": "SELECT",
    "--color-accent": "ACCENT",
    "--color-on-accent": "BG",
    "--color-danger": "DANGER",
    "--color-warning": "FOLDER",
}

# Settings window geometry (single source shared by the dialog and its layout tests).
SETTINGS_SIDEBAR = 176
SETTINGS_MIN_W = 640
SETTINGS_MAX_W = 720

# Launcher surface tokens derived from the astryx scales above.
ICON_TILE = 30
ROW_RADIUS = RADIUS["element"]
PANEL_RADIUS = RADIUS["container"]
HOVER_ALPHA = 26
SELECTED_TINT_ALPHA = 22
ROW_PAD_X = SPACE["3"]
ROW_TITLE_PX = TYPE["body"]
ROW_SUBTITLE_PX = TYPE["label"]

_PALETTES = {
    "midnight": {
        "BG": "#0a0a0a", "BORDER": "#2a2a2a", "TEXT": "#f2f2f2", "MUTED": "#9a9a9a",
        "HEADER": "#7d7d7d", "SELECT": "#3d434b", "ACCENT": "#d8d8d8", "ACCENT_2": "#9aa0a8",
        "FOLDER": "#e0a94b", "DANGER": "#ef5b52", "PANEL_TOP": "#1b1b1b", "PANEL_BOTTOM": "#111111",
        "SURFACE": "#181818", "SURFACE_2": "#222222",
    },
    "iris": {
        "BG": "#0b0a14", "BORDER": "#302a4d", "TEXT": "#f4f1ff", "MUTED": "#aaa6c8",
        "HEADER": "#817ab5", "SELECT": "#3b3268", "ACCENT": "#c9b8ff", "ACCENT_2": "#9d8bff",
        "FOLDER": "#e5b55e", "DANGER": "#f07086", "PANEL_TOP": "#191633", "PANEL_BOTTOM": "#0f0d1d",
        "SURFACE": "#15122a", "SURFACE_2": "#262047",
    },
    "forest": {
        "BG": "#08110d", "BORDER": "#263a2c", "TEXT": "#edf7ef", "MUTED": "#9bb3a1",
        "HEADER": "#739780", "SELECT": "#2c4b37", "ACCENT": "#bfe6c8", "ACCENT_2": "#82c996",
        "FOLDER": "#e0a94b", "DANGER": "#ef7364", "PANEL_TOP": "#142118", "PANEL_BOTTOM": "#0b1510",
        "SURFACE": "#121d15", "SURFACE_2": "#1f3024",
    },
    "graphite": {
        "BG": "#0d0c0b", "BORDER": "#2b2926", "TEXT": "#f5f2ee", "MUTED": "#a09b94",
        "HEADER": "#7f7a72", "SELECT": "#3a3631", "ACCENT": "#e8c07a", "ACCENT_2": "#c79a56",
        "FOLDER": "#e0a94b", "DANGER": "#ef5b52", "PANEL_TOP": "#1a1815", "PANEL_BOTTOM": "#100f0d",
        "SURFACE": "#171512", "SURFACE_2": "#211e1a",
    },
    "nord": {
        "BG": "#0d1015", "BORDER": "#262e3a", "TEXT": "#e8eef5", "MUTED": "#94a2b5",
        "HEADER": "#71808f", "SELECT": "#2c3a4c", "ACCENT": "#a9c6e8", "ACCENT_2": "#7fa3cc",
        "FOLDER": "#e0a94b", "DANGER": "#ef6a6a", "PANEL_TOP": "#161c24", "PANEL_BOTTOM": "#0e1218",
        "SURFACE": "#131820", "SURFACE_2": "#1c242f",
    },
    "ocean": {
        "BG": "#061013", "BORDER": "#1d3a42", "TEXT": "#e9f6f8", "MUTED": "#93b3ba",
        "HEADER": "#6e98a2", "SELECT": "#1e4a56", "ACCENT": "#7fdce8", "ACCENT_2": "#45b6c9",
        "FOLDER": "#e0a94b", "DANGER": "#ef6a5e", "PANEL_TOP": "#0d2026", "PANEL_BOTTOM": "#071417",
        "SURFACE": "#0c1b20", "SURFACE_2": "#143038",
    },
    "ember": {
        "BG": "#120a08", "BORDER": "#3a241d", "TEXT": "#f8ede8", "MUTED": "#b59a90",
        "HEADER": "#9a7466", "SELECT": "#4d2a20", "ACCENT": "#f2a07a", "ACCENT_2": "#d97a52",
        "FOLDER": "#e0a94b", "DANGER": "#f26b5e", "PANEL_TOP": "#22120d", "PANEL_BOTTOM": "#150b08",
        "SURFACE": "#1b0f0b", "SURFACE_2": "#2b1712",
    },
    "rose": {
        "BG": "#100810", "BORDER": "#3a2340", "TEXT": "#f9edf7", "MUTED": "#b79ab8",
        "HEADER": "#9a7499", "SELECT": "#472653", "ACCENT": "#f0a6d2", "ACCENT_2": "#d97ab0",
        "FOLDER": "#e5b55e", "DANGER": "#f0708a", "PANEL_TOP": "#1d0f21", "PANEL_BOTTOM": "#130815",
        "SURFACE": "#170c1a", "SURFACE_2": "#271530",
    },
    # Light palettes — high-contrast on light backgrounds
    "light": {
        "BG": "#f5f5f5", "BORDER": "#ccc", "TEXT": "#111", "MUTED": "#666",
        "HEADER": "#555", "SELECT": "#2b2b2b", "ACCENT": "#0066cc", "ACCENT_2": "#0055aa",
        "FOLDER": "#e0a94b", "DANGER": "#cc4444", "PANEL_TOP": "#eeeeee", "PANEL_BOTTOM": "#ffffff",
        "SURFACE": "#fafafa", "SURFACE_2": "#f0f0f0",
    },
    "sand": {
        "BG": "#faf0e5", "BORDER": "#d9c3a6", "TEXT": "#2b2218", "MUTED": "#6b5b4b",
        "HEADER": "#7a6a56", "SELECT": "#3d3428", "ACCENT": "#8b6b3a", "ACCENT_2": "#705830",
        "FOLDER": "#e0a94b", "DANGER": "#c45241", "PANEL_TOP": "#f0e2d0", "PANEL_BOTTOM": "#e5d5c5",
        "SURFACE": "#fcf8f2", "SURFACE_2": "#f2e8dc",
    },
}
THEME_LABELS = (("midnight", "Midnight"), ("graphite", "Graphite"), ("nord", "Nord"),
                ("ocean", "Ocean"), ("forest", "Forest"), ("iris", "Iris"),
                ("rose", "Rose"), ("ember", "Ember"), ("light", "Light"), ("sand", "Sand"))


def _luminance(hex_colour: str) -> float:
    """Perceived brightness of a palette background, so the groups never need hand-keeping."""
    h = hex_colour.lstrip("#")
    r, g, b = (int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


# The settings picker shows two groups instead of ten flat rows: a light theme picked by
# mistake is a bright panel at 3am, and burying them in one list makes that likelier.
THEME_GROUPS: dict[str, tuple[tuple[str, str], ...]] = {"Dark": (), "Light": ()}
for _tid, _label in THEME_LABELS:
    _key = "Light" if _luminance(_PALETTES[_tid]["BG"]) > 0.5 else "Dark"
    THEME_GROUPS[_key] += ((_tid, _label),)
del _tid, _label, _key

_QSS_TEMPLATE = """
* {{ font-family: {FONT}; color: {TEXT}; }}
QLineEdit#search {{ background: transparent; border: none; font-size: 19px; selection-background-color: {SELECT}; }}
QLineEdit#searchbox {{ background: transparent; border: none; padding: 0; font-size: 13px; selection-background-color: {SELECT}; }}
QLineEdit#notesearch {{ background: transparent; border: none; padding: 0; font-size: 13px; selection-background-color: {SELECT}; }}
QLineEdit#notetitle {{ background: transparent; border: none; font-size: 15px; font-weight: 500; padding: 2px 0; }}
QWidget#band {{ background: transparent; border: none; }}
QLabel#quickai {{ color: {MUTED}; font-size: 12px; font-weight: 600; padding-right: 2px; }}
QWidget#searchwrap, QWidget#notesearchwrap {{ background: rgba(255,255,255,0.035); border: 1px solid rgba(255,255,255,0.07);
                                                 border-radius: 12px; }}
QWidget#notesearchwrap {{ border-radius: 9px; background: rgba(255,255,255,0.045); }}
QTextEdit#noteeditor {{ background: rgba(255,255,255,0.025); border: 1px solid rgba(255,255,255,0.075);
                         border-radius: 12px; padding: 16px; font-size: 14px; color: {TEXT};
                         selection-background-color: {SELECT}; }}
QListView, QTextBrowser {{ background: transparent; border: none; outline: none; }}
QFrame#sep {{ background: rgba(255,255,255,0.07); max-height: 1px; min-height: 1px; border: none; }}
QFrame#vsep {{ background: rgba(255,255,255,0.065); max-width: 1px; min-width: 1px; border: none; }}
QFrame#searchsep {{ background: rgba(255,255,255,0.22); max-width: 1px; min-width: 1px; border: none; }}
QLabel {{ background: transparent; }}
QLabel#muted {{ color: {MUTED}; font-size: 12px; }}
QLabel#path {{ color: {MUTED}; font-size: 12px; }}
QLabel#key {{ background: rgba(255,255,255,0.075); border: 1px solid rgba(255,255,255,0.055); border-radius: 5px;
               padding: 3px 7px; font-size: 11px; font-weight: 600; color: {TEXT}; }}
QLabel#countbadge {{ background: rgba(255,255,255,0.075); border-radius: 7px; padding: 1px 7px;
                      color: {MUTED}; font-size: 10px; font-weight: 600; }}
QLabel#toast {{ background: {SURFACE_2}; border: 1px solid {BORDER}; border-radius: 10px;
                 padding: 9px 16px; font-size: 12px; }}
QPushButton {{ background: transparent; border: none; }}
QPushButton#chip {{ background: rgba(255,255,255,0.10); border-radius: 12px;
                     padding: 4px 12px; color: {ACCENT}; font-size: 12px; font-weight: 600; }}
QPushButton#chip:hover {{ background: rgba(255,255,255,0.16); }}
QPushButton#chip:pressed {{ background: rgba(255,255,255,0.22); }}
QPushButton#filterpill {{ background: rgba(255,255,255,0.035); border: 1px solid rgba(255,255,255,0.09);
                           border-radius: 8px; padding: 5px 10px; color: {TEXT}; font-size: 12px; }}
QPushButton#filterpill:hover {{ background: rgba(255,255,255,0.07); border-color: rgba(255,255,255,0.14); }}
QPushButton#filterpill:pressed {{ background: rgba(255,255,255,0.12); }}
QPushButton#tab {{ background: transparent; border: none; border-radius: 8px; padding: 5px 10px; color: {MUTED}; font-size: 12px; }}
QPushButton#tab:hover {{ background: rgba(255,255,255,0.05); color: {TEXT}; }}
QPushButton#tab:pressed {{ background: rgba(255,255,255,0.10); }}
QPushButton#tab[active="true"] {{ color: {TEXT}; font-weight: 600; background: rgba(255,255,255,0.065); }}
QPushButton#iconbtn {{ border-radius: 9px; padding: 6px; }}
QPushButton#iconbtn:hover {{ background: rgba(255,255,255,0.14); }}
QPushButton#iconbtn:pressed {{ background: rgba(255,255,255,0.20); }}
QLabel#quicktitle {{ color: {MUTED}; font-size: 14px; font-weight: 600; }}
QTextEdit#quickeditor {{ background: transparent; border: none; padding: 6px 16px; font-size: 16px;
                          color: {TEXT}; selection-background-color: {SELECT}; }}
QPushButton#plusbtn {{ border-radius: 8px; font-size: 20px; font-weight: 600; color: {TEXT}; background: transparent; }}
QPushButton#plusbtn:hover {{ background: rgba(255,255,255,0.08); }}
QPushButton#plusbtn:pressed {{ background: rgba(255,255,255,0.14); }}
QPushButton#quicktool {{ border-radius: 7px; padding: 3px 7px; color: {MUTED}; background: transparent; }}
QPushButton#quicktool:hover {{ background: rgba(255,255,255,0.08); color: {TEXT}; }}
QPushButton#quicktool:pressed {{ background: rgba(255,255,255,0.14); }}
QPushButton#menudot {{ border: none; border-radius: 15px; }}
QFrame#dropdown {{ background: {SURFACE_2}; border: 1px solid {BORDER}; border-radius: 12px; }}
QFrame#dropdown QLineEdit {{ background: rgba(255,255,255,0.055); border: 1px solid rgba(255,255,255,0.10);
                              border-radius: 8px; padding: 7px 10px; selection-background-color: {SELECT}; }}
QFrame#dropdown QLineEdit:focus {{ border-color: {ACCENT_2}; }}
QFrame#dropdown QListWidget {{ background: transparent; border: none; }}
QPushButton#rownbtn {{ background: transparent; border: none; border-radius: 7px; padding: 3px; }}
QPushButton#rownbtn:hover {{ background: rgba(255,255,255,0.08); }}
QPushButton#rownbtn:pressed {{ background: rgba(255,255,255,0.14); }}
QListWidget#dropdownlist {{ background: transparent; border: none; outline: none; }}
QListWidget#dropdownlist::item {{ border: none; border-radius: 8px; padding: 5px 10px; margin: 1px 2px; color: {TEXT}; }}
QListWidget#dropdownlist::item:selected {{ background: {SELECT}; }}
QListWidget#dropdownlist::item:hover {{ background: rgba(255,255,255,0.05); }}
QPushButton#footerbtn {{ color: {MUTED}; font-size: 11px; padding: 4px 7px; border-radius: 7px; }}
QPushButton#footerbtn:hover {{ background: rgba(255,255,255,0.07); color: {TEXT}; }}
QPushButton#footerbtn:pressed {{ background: rgba(255,255,255,0.12); }}
QPushButton#winbtn {{ background: transparent; border: none; border-radius: 7px; padding: 6px; }}
QPushButton#winbtn:hover {{ background: rgba(255,255,255,0.08); }}
QPushButton#winbtn:pressed {{ background: rgba(255,255,255,0.16); }}
QPushButton#winbtn#close:hover {{ background: rgba(239,91,82,0.22); }}
QScrollBar:vertical {{ width: 8px; background: transparent; margin: 4px 2px; }}
QScrollBar::handle:vertical {{ background: {ACCENT_2}; border-radius: 3px; min-height: 30px; }}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background: transparent; }}

QMenu {{ background: {SURFACE}; border: 1px solid {BORDER}; border-radius: 10px; padding: 6px; }}
QMenu::item {{ background: transparent; border-radius: 7px; padding: 7px 26px 7px 10px; font-size: 12px; }}
QMenu::item:selected {{ background: {SELECT}; }}
QMenu::separator {{ height: 1px; background: {BORDER}; margin: 5px 8px; }}
QToolTip {{ background: {PANEL_TOP}; color: {TEXT}; border: 1px solid {BORDER};
             border-radius: 6px; padding: 5px 8px; font-size: 11px; }}

QDialog {{ background: {BG}; }}
QDialog QLabel {{ font-size: {TYPE_BODY}px; }}
QDialog QLabel#muted, QDialog QLabel#path {{ color: {MUTED}; font-size: {TYPE_CAPTION}px; }}
QLabel#settingsheading {{ font-size: {TYPE_HEADING}px; font-weight: 600; }}
QLabel#settingstitle {{ font-size: {TYPE_TITLE}px; font-weight: 600; }}
QWidget#settingsside {{ background: rgba(255,255,255,0.03); }}
QPushButton#settingsnav {{ text-align: left; padding: 0 {SPACE_3}px; border: none;
                           border-radius: {RADIUS_ELEMENT}px; color: {TEXT};
                           font-size: {TYPE_BODY}px; font-weight: 500; background: transparent; }}
QPushButton#settingsnav:hover {{ background: {SURFACE_2_60}; }}
QPushButton#settingsnav:checked {{ background: {SURFACE_2}; color: {TEXT}; font-weight: 600; }}
QPushButton#settingsnav:focus {{ border: {FOCUS_WIDTH}px solid {ACCENT}; }}
QDialog QLineEdit, QDialog QKeySequenceEdit, QDialog QComboBox, QDialog QPlainTextEdit {{ background: rgba(255,255,255,0.055); border: {BORDER_WIDTH}px solid rgba(255,255,255,0.10);
         border-radius: {RADIUS_ELEMENT}px; padding: 5px 9px; font-size: {TYPE_BODY}px; selection-background-color: {SELECT}; }}
QDialog QLineEdit, QDialog QKeySequenceEdit, QDialog QComboBox {{ min-height: 18px; max-height: 18px; }}
QDialog QLineEdit:focus, QDialog QComboBox:focus, QDialog QKeySequenceEdit:focus, QDialog QPlainTextEdit:focus {{ border: {FOCUS_WIDTH}px solid {ACCENT}; }}
QDialog QComboBox QAbstractItemView {{ background: {SURFACE_2}; selection-background-color: {SELECT}; }}
QDialog QGroupBox {{ border: {BORDER_WIDTH}px solid {BORDER}; border-radius: {RADIUS_CONTAINER}px; margin-top: 14px; padding: 14px 12px 10px 12px; }}
QDialog QGroupBox::title {{ subcontrol-origin: margin; left: 12px; padding: 0 6px; color: {HEADER}; font-size: {TYPE_LABEL}px; font-weight: 600; background: {BG}; }}
QCheckBox {{ spacing: 8px; }}
QCheckBox::indicator {{ width: 15px; height: 15px; border: 1px solid rgba(255,255,255,0.20);
                         border-radius: 4px; background: rgba(255,255,255,0.045); }}
QCheckBox::indicator:hover {{ border-color: {ACCENT_2}; }}
QCheckBox::indicator:checked {{ background: {SELECT}; border-color: {ACCENT_2}; image: url("{CHECK_ICON}"); }}
QCheckBox::indicator:checked:hover {{ background: {ACCENT_2}; }}
QPushButton#primary {{ background: {SELECT}; border: 1px solid {BORDER}; border-radius: 9px;
                        padding: 7px 18px; font-weight: 600; }}
QPushButton#primary:hover {{ background: {ACCENT_2}; }}
QPushButton#primary:pressed {{ background: {ACCENT}; }}
QPushButton#primary:focus {{ border: {FOCUS_WIDTH}px solid {ACCENT}; }}
QPushButton#secondary {{ background: rgba(255,255,255,0.05); border: 1px solid rgba(255,255,255,0.075);
                          border-radius: 8px; padding: 6px 12px; font-size: 12px; }}
QPushButton#secondary:hover {{ background: rgba(255,255,255,0.09); }}
QPushButton#secondary:pressed {{ background: rgba(255,255,255,0.14); }}
QPushButton#secondary:focus, QPushButton#newnote:focus {{ border: {FOCUS_WIDTH}px solid {ACCENT}; }}
QPushButton#newnote {{ background: {SELECT}; border: 1px solid {BORDER}; border-radius: 8px;
                        padding: 0 13px; font-size: 12px; font-weight: 600; color: {TEXT}; }}
QPushButton#newnote:hover {{ background: {ACCENT_2}; }}
QPushButton#newnote:pressed {{ background: {SURFACE_2}; }}
QPushButton#danger {{ background: transparent; border: 1px solid {DANGER}; border-radius: 8px; padding: 6px 14px;
                       color: {DANGER}; font-weight: 600; font-size: 12px; }}
QPushButton#danger:hover {{ background: rgba(239,91,82,0.13); }}
QPushButton#danger:pressed {{ background: rgba(239,91,82,0.22); }}
QPushButton#danger:focus {{ border: {FOCUS_WIDTH}px solid {DANGER}; }}
"""


def theme_ids() -> tuple[str, ...]:
    return tuple(_PALETTES)


def _hex_rgb(value: str) -> tuple[int, int, int]:
    h = value.strip().lstrip("#")
    if len(h) == 3:
        h = "".join(ch * 2 for ch in h)
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def _rgba_literal(value: str, alpha: float) -> str:
    r, g, b = _hex_rgb(value)
    return f"rgba({r},{g},{b},{alpha})"


def _build_qss(palette: dict[str, str]) -> str:
    extras = {
        "FONT": FONT,
        "CHECK_ICON": CHECK_ICON,
        "RADIUS_INNER": radius("inner"),
        "RADIUS_ELEMENT": radius("element"),
        "RADIUS_CONTAINER": radius("container"),
        "RADIUS_PAGE": radius("page"),
        "RADIUS_FULL": radius("full"),
        "SPACE_0": space("0"),
        "SPACE_1": space("1"),
        "SPACE_2": space("2"),
        "SPACE_3": space("3"),
        "SPACE_4": space("4"),
        "SPACE_5": space("5"),
        "SPACE_6": space("6"),
        "SPACE_8": space("8"),
        "TYPE_CAPTION": type_px("caption"),
        "TYPE_LABEL": type_px("label"),
        "TYPE_BODY": type_px("body"),
        "TYPE_TITLE": type_px("title"),
        "TYPE_HEADING": type_px("heading"),
        "BORDER_WIDTH": BORDER_WIDTH,
        "FOCUS_WIDTH": BORDER_WIDTH * 2,
        "SURFACE_2_60": _rgba_literal(palette["SURFACE_2"], 0.6),
    }
    return _QSS_TEMPLATE.format_map({**palette, **extras}).strip()


def token(name: str) -> str:
    """Resolve an astryx semantic colour name against the active palette."""
    return globals()[SEMANTIC[name]]


def radius(name: str) -> int:
    return RADIUS[name]


def space(step: str) -> int:
    return SPACE[step]


def type_px(name: str) -> int:
    return TYPE[name]


def rgba(key: str, alpha) -> str:
    """One palette colour as a CSS rgba() string."""
    from PySide6.QtGui import QColor

    c = QColor(globals()[key])
    return f"rgba({c.red()},{c.green()},{c.blue()},{alpha})"


def qcolor(key: str, alpha: int = 255):
    """One palette colour as a QColor with an explicit alpha."""
    from PySide6.QtGui import QColor

    c = QColor(globals()[key])
    c.setAlpha(alpha)
    return c


def css(sheet: str) -> str:
    """Translate a widget's literal colours into the active palette."""
    if not sheet:
        return sheet
    out = re.sub(r"rgba\(\s*255\s*,\s*255\s*,\s*255\s*,\s*([\d.]+)\s*\)",
                 lambda m: rgba("TEXT", m.group(1)), sheet)
    out = re.sub(r"rgba\(\s*239\s*,\s*91\s*,\s*82\s*,\s*([\d.]+)\s*\)",
                 lambda m: rgba("DANGER", m.group(1)), out)
    out = re.sub(r"rgba\(\s*232\s*,\s*232\s*,\s*232\s*,\s*([\d.]+)\s*\)",
                 lambda m: rgba("ACCENT", m.group(1)), out)
    out = re.sub(r"rgba\(\s*0\s*,\s*0\s*,\s*0\s*,\s*([\d.]+)\s*\)",
                 lambda m: rgba("BG", m.group(1)), out)
    out = out.replace("#ff8f86", globals()["DANGER"]).replace("#9a9a9a", globals()["MUTED"])
    out = out.replace("#161616", globals()["SURFACE"]).replace("#151515", globals()["SURFACE"])
    out = out.replace("#1d1d1d", globals()["PANEL_TOP"]).replace("#0e0e0e", globals()["BG"])
    out = out.replace("#111111", globals()["BG"])
    for palette in _PALETTES.values():
        for key, value in palette.items():
            if value != globals()[key]:
                out = out.replace(value, globals()[key])
    return out


_QT_SET_STYLE = None


def _install_style_hook() -> None:
    """Remember each widget's raw stylesheet so a theme change can re-render it."""
    global _QT_SET_STYLE
    from PySide6.QtWidgets import QWidget

    if _QT_SET_STYLE is not None or getattr(QWidget.setStyleSheet, "_theme_hook", False):
        return
    original = QWidget.setStyleSheet

    def hooked(self, sheet):
        self.setProperty("_theme_qss", sheet)
        return original(self, css(sheet) if sheet else sheet)

    hooked._theme_hook = True
    QWidget.setStyleSheet = hooked
    _QT_SET_STYLE = original


def set_style(widget, sheet: str) -> None:
    """Set a widget stylesheet that follows future theme changes."""
    _install_style_hook()
    widget.setProperty("_theme_qss", sheet)
    _QT_SET_STYLE(widget, css(sheet) if sheet else sheet)


def _app_palette(palette: dict[str, str]):
    from PySide6.QtGui import QColor, QPalette

    p = QPalette()
    p.setColor(QPalette.ColorRole.Window, QColor(palette["BG"]))
    p.setColor(QPalette.ColorRole.Base, QColor(palette["SURFACE"]))
    p.setColor(QPalette.ColorRole.AlternateBase, QColor(palette["SURFACE_2"]))
    p.setColor(QPalette.ColorRole.Text, QColor(palette["TEXT"]))
    p.setColor(QPalette.ColorRole.WindowText, QColor(palette["TEXT"]))
    p.setColor(QPalette.ColorRole.Button, QColor(palette["SURFACE_2"]))
    p.setColor(QPalette.ColorRole.ButtonText, QColor(palette["TEXT"]))
    p.setColor(QPalette.ColorRole.Highlight, QColor(palette["SELECT"]))
    p.setColor(QPalette.ColorRole.HighlightedText, QColor(palette["TEXT"]))
    p.setColor(QPalette.ColorRole.ToolTipBase, QColor(palette["PANEL_TOP"]))
    p.setColor(QPalette.ColorRole.ToolTipText, QColor(palette["TEXT"]))
    return p


def apply_theme(name: str, app=None) -> str:
    """Select a theme by id, refresh the QSS on live widgets, return the new stylesheet."""
    global NAME, QSS
    palette = _PALETTES.get(name, _PALETTES[DEFAULT_THEME])
    NAME = name if name in _PALETTES else DEFAULT_THEME
    globals().update(palette)
    _install_style_hook()
    QSS = css(_build_qss(palette))
    try:
        from .widgets import clear_caches
        clear_caches()
    except ImportError:
        pass
    if app is not None:
        from PySide6.QtWidgets import QApplication

        app.setPalette(_app_palette(palette))
        app.setStyleSheet(QSS)
        for widget in QApplication.allWidgets():
            sheet = widget.styleSheet()
            raw = widget.property("_theme_qss") or sheet
            if sheet:
                widget.setProperty("_theme_qss", raw)
                _QT_SET_STYLE(widget, css(raw))
    return QSS


NAME = DEFAULT_THEME
globals().update(_PALETTES[DEFAULT_THEME])
QSS = css(_build_qss(_PALETTES[DEFAULT_THEME]))
_install_style_hook()
