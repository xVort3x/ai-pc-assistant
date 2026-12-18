"""capture-launcher: render the launcher and Settings into a golden frame matrix.

Run: `.venv\\Scripts\\python.exe tools\\capture_launcher.py`
Writes 17 PNGs plus `index.html` into `docs/qa/golden/`.

The matrix is width (600, 820) x scale (1.0, 2.0) x theme (midnight, light) x surface
(results, settings), plus one results frame with motion off. `scale` is a raster
scale (the frame is re-painted under a scaled painter, like a Retina capture); the
200% *text* stress lives in `tests/test_visual_matrix.py`.
"""
from __future__ import annotations

import os
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PySide6.QtCore import QPoint, QRect, QSize, Qt
from PySide6.QtGui import QImage, QPainter, QRegion
from PySide6.QtWidgets import QApplication, QWidget

from pcassistant.core.models import ActionType, Kind, Result
from pcassistant.ui import theme

COMPACT_CANVAS_H = 420
FULL_CANVAS_H = 520
SETTINGS_CANVAS_H = 580


@dataclass(frozen=True)
class Shot:
    name: str
    width: int
    scale: float
    theme: str
    surface: str          # "results" | "settings"
    motion: bool


SHOTS: list[Shot] = [
    Shot(f"{width}_{scale}_{name}_{surface}_motion-1", width, scale, name, surface, True)
    for width in (600, 820)
    for scale in (1.0, 2.0)
    for name in ("midnight", "light")
    for surface in ("results", "settings")
] + [Shot("600_1.0_midnight_results_motion-0", 600, 1.0, "midnight", "results", False)]


def _app() -> QApplication:
    return QApplication.instance() or QApplication([])


def _seeded_results() -> list[Result]:
    """Four mixed-kind rows: app, file, feature and command."""
    return [
        Result("Spotify", Kind.APP, ActionType.LAUNCH, r"C:\Apps\Spotify.exe", badge="App"),
        Result("Quarterly forecast.xlsx", Kind.FILE, ActionType.OPEN_PATH,
               r"C:\Users\kiank\Downloads\Quarterly forecast.xlsx",
               subtitle=r"C:\Users\kiank\Downloads"),
        Result("Calculator", Kind.FEATURE, ActionType.OPEN_FEATURE, "calculator",
               subtitle="Keypad, algebra and word sums", badge="Feature",
               details={"glyph": "calculator"}),
        Result("ipconfig /flushdns", Kind.COMMAND, ActionType.RUN_COMMAND,
               "ipconfig /flushdns", details={"glyph": "terminal"}),
    ]


def canvas_size(shot: Shot) -> tuple[int, int]:
    """Logical size of the frame: the surface's room, never smaller than the surface."""
    if shot.surface == "settings":
        return max(shot.width, theme.SETTINGS_MIN_W), SETTINGS_CANVAS_H
    return shot.width, FULL_CANVAS_H if shot.width >= 820 else COMPACT_CANVAS_H


def expected_size(shot: Shot) -> QSize:
    w, h = canvas_size(shot)
    return QSize(int(round(w * shot.scale)), int(round(h * shot.scale)))


def _results_surface(services, roots: dict[str, str], shot: Shot):
    from pcassistant.ui.main_window import LauncherWindow
    w = LauncherWindow(services, roots, auto_hide=False, sync=True)
    if (shot.width >= 820) == w._compact:
        w.toggle_compact(save=False)
    w.show()
    _app().processEvents()
    w.model.set_results(_seeded_results(), sections=False, searched=True)
    w._fit_list()
    w._fit_window()
    w._on_selection()
    if shot.motion:
        # Exercise the entrance, then capture its settled frame (row fade is at 1.0).
        w.list.animate = True
        w.list.start_reveal()
        w.list._reveal_on = False
    _app().processEvents()
    return w


def _settings_surface(services, shot: Shot):
    from pcassistant.ui.settings_dialog import SettingsDialog
    dlg = SettingsDialog(services.settings, page="appearance")
    dlg.setStyleSheet(theme.QSS)
    dlg.show()
    _app().processEvents()
    width = min(max(shot.width, theme.SETTINGS_MIN_W), theme.SETTINGS_MAX_W)
    dlg.resize(width, SETTINGS_CANVAS_H)
    _app().processEvents()
    return dlg


def render(shot: Shot) -> QImage:
    """Paint one shot into its frame. Always the same pixels for the same shot."""
    from pcassistant.bootstrap import build_services
    from tests.helpers import FakeBackend, builtin_preview

    app = _app()
    theme.apply_theme(shot.theme, app)
    with tempfile.TemporaryDirectory() as tmp:
        services = build_services(directory=Path(tmp), backend=FakeBackend(), scanners=[])
        builtin_preview(services)
        services.settings.value.animations_enabled = shot.motion
        roots = {n: tmp for n in ("Home", "Downloads", "Documents", "Pictures", "Music", "Videos")}
        surface = (_settings_surface(services, shot) if shot.surface == "settings"
                   else _results_surface(services, roots, shot))
        try:
            cw, ch = canvas_size(shot)
            img = QImage(expected_size(shot), QImage.Format.Format_ARGB32)
            img.fill(Qt.GlobalColor.transparent)
            painter = QPainter(img)
            painter.scale(shot.scale, shot.scale)
            size = surface.size()
            x = max(0, (cw - size.width()) // 2)
            y = 0 if shot.surface == "results" else max(0, (ch - size.height()) // 2)
            surface.render(painter, QPoint(x, y), QRegion(),
                           QWidget.RenderFlag.DrawChildren)
            painter.end()
            img.setText("shot", shot.name)
            return img
        finally:
            surface.close()


def _index_html() -> str:
    cards = "\n".join(
        f'      <figure><img src="{shot.name}.png" alt="{shot.name}">'
        f'<figcaption>{shot.width}px · {shot.scale:g}× · {shot.theme} · {shot.surface}'
        f'{" · motion off" if not shot.motion else ""}</figcaption></figure>'
        for shot in SHOTS
    )
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>Flux launcher — golden matrix</title>
<style>
  body {{ margin: 24px; background: #0d0f12; color: #e8e8e8;
         font: 13px/1.5 "Segoe UI", system-ui, sans-serif; }}
  h1 {{ font-size: 20px; font-weight: 600; margin: 0 0 4px; }}
  p {{ color: #9aa0a6; margin: 0 0 20px; }}
  .grid {{ display: grid; grid-template-columns: repeat(auto-fill, minmax(360px, 1fr)); gap: 18px; }}
  figure {{ margin: 0; background: #15181d; border: 1px solid #23272e; border-radius: 10px;
            padding: 10px; }}
  img {{ width: 100%; height: auto; display: block; border-radius: 6px; }}
  figcaption {{ color: #9aa0a6; font-size: 12px; padding-top: 8px; }}
</style>
</head>
<body>
  <h1>Flux launcher — golden matrix</h1>
  <p>17 frames: 600/820 px × 100%/200% × midnight/light × results/settings, plus motion off.
     200% is a raster scale; text-scale stress is covered by tests/test_visual_matrix.py.</p>
  <div class="grid">
{cards}
  </div>
</body>
</html>
"""


def main(out_dir: Path) -> int:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    out_dir.mkdir(parents=True, exist_ok=True)
    _app()
    for shot in SHOTS:
        img = render(shot)
        img.save(str(out_dir / f"{shot.name}.png"))
    (out_dir / "index.html").write_text(_index_html(), encoding="utf-8")
    print(f"wrote {len(SHOTS)} frames to {out_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(Path(sys.argv[1]) if len(sys.argv) > 1
                          else Path(__file__).resolve().parent.parent / "docs" / "qa" / "golden"))
