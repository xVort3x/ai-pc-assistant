"""Build assets/app.ico: from a source image, or the app mark when there is none.

    .venv\\Scripts\\python.exe tools\\make_icon.py                      # the drawn mark (the launcher logo)
    .venv\\Scripts\\python.exe tools\\make_icon.py "C:\\path\\flux icon.ico"   # the final icon

A source image is resampled into the sizes Windows actually asks for (16 for the title
bar, 32 for the tray, 48 for Explorer, 256 for the large views), because a single huge
image scaled down by the shell looks muddy. The source is kept as assets/app-master.<ext>.
"""
from __future__ import annotations

import os
import struct
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, Qt  # noqa: E402
from PySide6.QtGui import QImage, QPainter  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from pcassistant.ui import icons, theme  # noqa: E402

SIZES = (16, 24, 32, 48, 64, 128, 256)


def _png(image: QImage) -> bytes:
    data = QByteArray()
    buf = QBuffer(data)
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    image.save(buf, "PNG")
    buf.close()
    return bytes(data)


def mark_png(size: int) -> bytes:
    """The app mark on its tile at one size, as PNG bytes."""
    image = QImage(size, size, QImage.Format.Format_ARGB32)
    image.fill(Qt.GlobalColor.transparent)
    p = QPainter(image)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.scale(size / 24.0, size / 24.0)
    # the tile's accent is the launcher's default theme, so the icon keeps matching the UI mark
    icons._draw("mark_tile", p, theme.qcolor("ACCENT"))
    p.end()
    return _png(image)


def source_png(master: QImage, size: int) -> bytes:
    """The final artwork at one size: smooth downscale, square, transparent where it is."""
    scaled = master.scaled(size, size, Qt.AspectRatioMode.KeepAspectRatio,
                           Qt.TransformationMode.SmoothTransformation)
    canvas = QImage(size, size, QImage.Format.Format_ARGB32)
    canvas.fill(Qt.GlobalColor.transparent)
    p = QPainter(canvas)
    p.drawImage((size - scaled.width()) // 2, (size - scaled.height()) // 2, scaled)
    p.end()
    return _png(canvas)


def build_ico(path: Path, images: list[tuple[int, bytes]]) -> Path:
    header = struct.pack("<HHH", 0, 1, len(images))
    entries, blobs = b"", b""
    offset = 6 + 16 * len(images)
    for size, png in images:
        # 0 means 256 in the ICO directory; planes and bit depth are 1 and 32 for PNG entries.
        entries += struct.pack("<BBBBHHII", size % 256, size % 256, 0, 0, 1, 32, len(png), offset)
        blobs += png
        offset += len(png)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(header + entries + blobs)
    return path


def main(argv: list[str]) -> int:
    QApplication([])
    assets = ROOT / "assets"
    if argv:
        src = Path(argv[0])
        master = QImage(str(src))
        if master.isNull():
            print(f"could not read {src}")
            return 1
        keep = assets / f"app-master{src.suffix.lower()}"
        keep.parent.mkdir(parents=True, exist_ok=True)
        keep.write_bytes(src.read_bytes())
        images = [(size, source_png(master, size)) for size in SIZES]
        out = build_ico(assets / "app.ico", images)
        print(f"wrote {out} from {src.name} ({len(images)} sizes); master kept as {keep.name}")
        return 0
    # No source: the drawn mark is the brand, so it owns the final icon outright.
    out = build_ico(assets / "app.ico", [(size, mark_png(size)) for size in SIZES])
    print(f"wrote {out} ({len(SIZES)} sizes)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
