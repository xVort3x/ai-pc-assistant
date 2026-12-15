"""What the Ctrl+Q preview shows for a path. Pure (no Qt), so it's testable; the panel only draws it."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from datetime import datetime

from .docpreview import (
    ARCHIVE_EXTS, AUDIO_EXTS, FONT_EXTS, MEDIA_EXTS, ODF_EXTS, RTF_EXTS,
    archive_html, binary_html, empty_html, epub_html, folder_html, font_html,
    gpx_html, media_html, odf_html, read_any_text, render_text_html, rtf_html,
    torrent_html, sqlite_html,
)
from .textextract import docx_html, extract_text, ext_of, pptx_html, xlsx_html

IMAGE_EXTS = frozenset({"png", "jpg", "jpeg", "gif", "bmp", "webp", "ico", "tif", "tiff", "svg"})
# Qt reads these only when its image plugins are installed; when it can't, the panel says so
# instead of pretending the file is empty.
MAYBE_IMAGE_EXTS = frozenset({"heic", "heif", "avif", "jxl", "dds", "exr", "hdr"})
SQLITE_EXTS = frozenset({"db", "sqlite", "sqlite3"})
MAX_LINES, MAX_CHARS, MAX_ENTRIES = 28, 2200, 14


@dataclass
class PreviewData:
    kind: str                         # image | pdf | text | folder | font | video | audio | none
    title: str
    meta: list[str] = field(default_factory=list)
    text: str = ""
    html: str = ""                    # formatted document body (Word/Excel/PowerPoint and everything else)
    entries: list[tuple[str, bool]] = field(default_factory=list)    # folder listing: (name, is_dir)
    more: int = 0


def is_media_file(path: str, ext: str) -> bool:
    """True when the file really is audio/video.

    ``.ts`` is both MPEG transport-stream video and TypeScript source, so it is told apart by its
    contents: a transport stream starts every 188-byte packet with the sync byte 0x47.
    """
    if ext not in MEDIA_EXTS:
        return False
    if ext != "ts":
        return True
    try:
        with open(path, "rb") as handle:
            head = handle.read(189)
    except OSError:
        return False
    return len(head) >= 189 and head[0] == 0x47 and head[188] == 0x47


def human_size(n: int) -> str:
    for unit, f in (("GB", 1024 ** 3), ("MB", 1024 ** 2), ("KB", 1024)):
        if n >= f:
            return f"{n / f:.1f} {unit}"
    return f"{n} B"


def _stamp(ts: float) -> str:
    return datetime.fromtimestamp(ts).strftime("%d/%m/%Y %H:%M")


def _clip(text: str, max_lines: int, max_chars: int) -> tuple[str, bool]:
    lines = text.replace("\r\n", "\n").split("\n")
    cut = "\n".join(lines[:max_lines])
    clipped = len(lines) > max_lines or len(cut) > max_chars
    return cut[:max_chars] + ("\n…" if clipped else ""), clipped


def build_preview(path: str, *, max_lines: int = MAX_LINES, max_chars: int = MAX_CHARS,
                  max_entries: int = MAX_ENTRIES, read_limit: int = 60_000) -> PreviewData | None:
    """None when the path no longer exists.

    The defaults keep the compact inline preview small; Quick Look asks for the whole file so its
    scrollable window can show real content instead of a 28-line teaser.
    """
    try:
        st = os.stat(path)
    except OSError:
        return None
    name = os.path.basename(path.rstrip("\\/")) or path
    if os.path.isdir(path):
        d = PreviewData("folder", name)
        try:
            with os.scandir(path) as it:
                rows = sorted(((e.name, e.is_dir(follow_symlinks=False)) for e in it),
                              key=lambda t: (not t[1], t[0].casefold()))
        except OSError:
            rows = []
        d.entries, d.more = rows[:max_entries], max(0, len(rows) - max_entries)
        d.meta = [f"{len(rows)} item{'s' if len(rows) != 1 else ''}", f"Modified {_stamp(st.st_mtime)}"]
        d.html = folder_html(name, d.entries, d.more, d.meta)
        return d
    e = ext_of(name)
    meta = [f"{e.upper()} file" if e else "File", human_size(st.st_size), f"Modified {_stamp(st.st_mtime)}"]
    if e in IMAGE_EXTS or e in MAYBE_IMAGE_EXTS:
        return PreviewData("image", name, meta)
    if e in SQLITE_EXTS:
        formatted = sqlite_html(path, read_limit)
        if formatted.strip():
            return PreviewData("text", name, meta, html=formatted)
    if is_media_file(path, e):
        # The panel plays these itself; the document is what it shows when no player is available.
        return PreviewData("audio" if e in AUDIO_EXTS else "video", name, meta,
                           html=media_html(path, meta, limit=read_limit))
    if e == "pdf":
        return PreviewData("pdf", name, meta)
    if e in ("docx", "docm", "dotx", "dotm"):
        formatted = docx_html(path, limit=read_limit)
        if formatted.strip():
            return PreviewData("text", name, meta, html=formatted)
    if e in ("xlsx", "xlsm", "xltx"):
        formatted = xlsx_html(path, limit=read_limit)
        if formatted.strip():
            return PreviewData("text", name, meta, html=formatted)
    if e in ("pptx", "pptm", "potx"):
        formatted = pptx_html(path, limit=read_limit)
        if formatted.strip():
            return PreviewData("text", name, meta, html=formatted)
    if e in ODF_EXTS:
        formatted = odf_html(path, limit=read_limit)
        if formatted.strip():
            return PreviewData("text", name, meta, html=formatted)
    if e == "epub":
        formatted = epub_html(path, limit=read_limit)
        if formatted.strip():
            return PreviewData("text", name, meta, html=formatted)
    if e in RTF_EXTS:
        formatted = rtf_html(path, limit=read_limit)
        if formatted.strip():
            return PreviewData("text", name, meta, html=formatted)
    if e in ARCHIVE_EXTS:
        formatted = archive_html(path, limit=read_limit)
        if formatted.strip():
            return PreviewData("text", name, meta, html=formatted)
    if e in ("torrent",):
        formatted = torrent_html(path, limit=read_limit)
        if formatted.strip():
            return PreviewData("text", name, meta, html=formatted)
    if e in ("gpx", "kml"):
        formatted = gpx_html(path, limit=read_limit) if e == "gpx" else ""
        if formatted.strip():
            return PreviewData("text", name, meta, html=formatted)
    if e in FONT_EXTS:
        return PreviewData("font", name, meta, html=font_html(path, meta, limit=read_limit))

    text = extract_text(path, limit=read_limit)
    if text is None:
        text = read_any_text(path, limit=read_limit)
    if text is not None:
        if text.strip():
            body, _clipped = _clip(text, max_lines, max_chars)
            return PreviewData("text", name, meta, text=body,
                               html=render_text_html(path, body, limit=max_chars))
        return PreviewData("text", name, meta, html=empty_html(path, meta))

    # Unknown binary: still show a real document with metadata, a hex dump and readable strings.
    return PreviewData("text", name, meta, html=binary_html(path, meta, limit=read_limit))
