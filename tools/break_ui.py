"""break-ui: paint every row shape with hostile data and prove the ink stays in its row.

Run: `.venv\\Scripts\\python.exe tools\\break_ui.py`
Exit code 0 when no finding exists, 1 when any row overflows or vanishes.
"""
from __future__ import annotations

import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QImage, QPainter
from PySide6.QtWidgets import QApplication

from pcassistant.core.models import ActionType, Kind, Result
from pcassistant.ui.widgets import ResultDelegate, ResultModel

WIDTHS = (200, 320, 600, 820)
ROW_H = 68
SCAN_STEP = 4
PAD = 600                       # canvas room right of the row so overflow is visible, not clipped


def _app() -> QApplication:
    return QApplication.instance() or QApplication([])


def R(title: str, kind: Kind, **kw) -> Result:
    action = kw.pop("action", ActionType.OPEN_PATH)
    target = kw.pop("target", title)
    return Result(title, kind, action, target, **kw)


def worst_case_results() -> list[tuple[str, Result]]:
    """Every hostile input class, paired with the name a report uses for it."""
    return [
        ("long filename", R("a" * 200 + "_quarterly_forecast_final_v7_APPROVED_copy(2).xlsx",
                            Kind.FILE, subtitle=r"C:\Users\kiank\Downloads")),
        ("300-char path", R("report.pdf", Kind.FILE,
                            subtitle="C:\\" + ("deep_folder\\" * 25) + "report.pdf")),
        ("email path", R("paystub.pdf", Kind.FILE,
                         subtitle=r"C:\Users\bartholomew.fitzgerald\AppData\Local\Microsoft\Windows"
                                  r"\INetCache\IE\Q7ZK3M8P\bartholomew.fitzgerald@"
                                  r"northwind-industries-holdings.example.com")),
        ("unicode name", R("\u4e2d\u6587\u6587\u6863_\U0001f4c4\u2013\u0634\u0631\u062d_\u00e9\u0301"
                           "\u200b\u200b\u200b" + "\u65e5\u672c\u8a9e" * 20 + ".pdf", Kind.FILE,
                           subtitle="C:\\Users\\kiank\\Documents\\\u00fcml\u00e4ut")),
        ("rtl title", R("\u0645\u0644\u0641 \u062a\u0642\u0631\u064a\u0631 \u0633\u0646\u0648\u064a "
                        "\u0645\u0647\u0645 \u062c\u062f\u0627\u064b " * 6, Kind.FILE,
                        subtitle="C:\\\u0645\u062c\u0644\u062f")),
        ("long badge", R("Chrome", Kind.APP, subtitle="", badge="B" * 200)),
        ("badge + sub", R("f.pdf", Kind.FILE, subtitle="x" * 300, badge="y" * 300)),
        ("quick long", R("T" * 300, Kind.QUICK, details={"shortcut": "Ctrl+Shift+Alt+Meta+F12"})),
        ("web query", R("Search the web", Kind.WEB, details={"query": "q" * 300})),
        ("ai ask", R("Ask Gemini", Kind.AI, details={"query": "explain " + "x" * 300,
                                                    "mode": "ask"})),
        ("one char", R("a", Kind.FILE, subtitle="C:\\")),
        ("empty title", R("", Kind.FILE, subtitle="", badge="", target="C:\\x")),
        ("feature row", R("Calculator", Kind.FEATURE, target="calculator",
                          subtitle="A keypad, algebra and sums written in words",
                          badge="Feature", details={"glyph": "calculator"})),
        ("feature long", R("Keyboard shortcuts", Kind.FEATURE, target="help", badge="Feature",
                           subtitle="A really long feature subtitle " * 8,
                           details={"glyph": "info"})),
        ("info row", R("No matching clipboard entries", Kind.INFO,
                       subtitle="Copy something and it will show up here " * 6,
                       details={"glyph": "info"})),
        ("command row", R("ipconfig /all /flushdns /displaydns " * 6, Kind.COMMAND,
                          target="ipconfig", details={"glyph": "terminal"})),
        ("notes row", R("Meeting notes \u2014 " + "\u4f1a\u8bae" * 30, Kind.FILE,
                        action=ActionType.OPEN_NOTES,
                        subtitle="note", details={})),
    ]


def _scan(img: QImage, width: int, height: int) -> tuple[int, int]:
    xs = [x for x in range(width) for y in range(0, height, SCAN_STEP)
          if img.pixelColor(x, y).alpha() > 8]
    return (min(xs), max(xs)) if xs else (0, 0)


def ink_span(img: QImage) -> tuple[int, int]:
    """Leftmost and rightmost column carrying visible ink in `img`."""
    return _scan(img, img.width(), img.height())


def _paint(res: Result, width: int, selected: bool) -> QImage:
    _app()
    img = QImage(width + PAD, ROW_H, QImage.Format.Format_ARGB32)
    img.fill(Qt.GlobalColor.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    ResultDelegate()._paint_row(p, QRectF(0, 0, width, ROW_H), res, selected)
    p.end()
    return img


def ink_bounds(res: Result, width: int, selected: bool = True) -> tuple[int, int]:
    """Paint one row into a row-sized canvas; return the ink's left and right pixel."""
    lo, hi = ink_span(_paint(res, width, selected))
    if hi == 0 and lo == 0:
        return (0, 0)
    return (lo, hi)


def judge(case: str, width: int, lo: int, hi: int, *, title: str = "") -> dict | None:
    """Return a finding for overflowing or vanished ink, or None when the row is clean."""
    if hi > width:
        return {"case": case, "width": width, "kind": "OVERFLOW", "lo": lo, "hi": hi}
    if hi == 0 and lo == 0 and (title or "").strip():
        return {"case": case, "width": width, "kind": "VANISHED", "lo": lo, "hi": hi}
    return None


def findings(widths: tuple[int, ...] = WIDTHS,
             cases: list[tuple[str, Result]] | None = None) -> list[dict]:
    out: list[dict] = []
    for name, res in (cases if cases is not None else worst_case_results()):
        for width in widths:
            for selected in (True, False):
                lo, hi = ink_bounds(res, width, selected)
                found = judge(name, width, lo, hi, title=res.title)
                if found:
                    found["selected"] = selected
                    out.append(found)
    return out


def model_health() -> tuple[bool, str]:
    """Large model sanity: 1000 rows build and read fast, empty model selects nothing."""
    m = ResultModel()
    m.set_results([], sections=True, searched=True)
    lines = [f"empty model: rows={m.rowCount()} first={m.first_result()} "
             f"selectable={m.first_selectable()}"]
    t = time.perf_counter()
    m.set_results([R(f"file_{i:04}.pdf", Kind.FILE, subtitle=f"C:\\d\\sub{i % 7}")
                   for i in range(1000)], sections=True, searched=True)
    build = (time.perf_counter() - t) * 1000
    t = time.perf_counter()
    for i in range(1000):
        m.result_at(i)
    scan = (time.perf_counter() - t) * 1000
    lines.append(f"1000 model: rows={m.rowCount()} build={build:.1f} ms read={scan:.1f} ms")
    return (m.rowCount() == 1002, "\n".join(lines))


def main() -> int:
    _app()
    found = findings()
    for f in found:
        state = "selected" if f["selected"] else "unselected"
        print(f"  {f['width']:4}px {f['case']:16} {state:10} "
              f"ink {f['lo']:4}..{f['hi']:4}  {f['kind']}")
    if not found:
        print("no break-ui findings at widths", WIDTHS)
    ok, report = model_health()
    print(report)
    print(f"\n{'FAIL' if found or not ok else 'PASS'}  findings: {len(found)}")
    return 0 if not found and ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
