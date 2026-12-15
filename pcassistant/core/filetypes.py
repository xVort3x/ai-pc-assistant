"""The file types the launcher knows about.

One place that says which extensions belong to which kind of file, so the launcher's
"All Types" menu, the natural-language parser and the file search all agree on what a
PDF, an Image or an Installer is.  Folders have no extension, so they live in the menu
as a *kind* rather than as a file type.
"""
from __future__ import annotations

import os

#: Menu label -> the extensions that belong to it (in menu order).
FILE_TYPES: dict[str, tuple[str, ...]] = {
    "PDF": ("pdf",),
    "Word": ("doc", "docx", "odt", "rtf"),
    "Excel": ("xls", "xlsx", "csv", "ods"),
    "PowerPoint": ("ppt", "pptx", "odp"),
    "Text": ("txt", "md", "log", "ini", "cfg"),
    "Images": ("jpg", "jpeg", "png", "gif", "webp", "heic", "bmp", "tiff", "svg"),
    "Video": ("mp4", "mkv", "mov", "avi", "webm", "wmv", "flv", "m4v"),
    "Audio": ("mp3", "wav", "flac", "m4a", "ogg", "aac", "wma"),
    "Archives": ("zip", "rar", "7z", "tar", "gz", "bz2", "xz"),
    "Installers": ("exe", "msi", "msix", "appx", "iso"),
    "Code": ("py", "pyw", "js", "mjs", "cjs", "ts", "tsx", "jsx", "java", "kt", "c", "h", "cpp",
             "hpp", "cs", "go", "rs", "rb", "php", "swift", "html", "htm", "css", "scss", "json",
             "xml", "yml", "yaml", "toml", "sql", "sh", "ps1", "bat", "lua", "r", "jl"),
}

#: Every extension the launcher knows, as one set (for quick membership tests).
ALL_EXTENSIONS: frozenset[str] = frozenset(e for group in FILE_TYPES.values() for e in group)


def extension_of(path: str) -> str:
    """The lower-cased extension of a path, without the dot ('' when there is none)."""
    return os.path.splitext(path)[1].lstrip(".").casefold()


def group_of(path: str) -> str:
    """The name of the file type a path belongs to ('' when it is none of them)."""
    ext = extension_of(path)
    for label, group in FILE_TYPES.items():
        if ext in group:
            return label
    return ""


def extensions(label: str) -> tuple[str, ...]:
    """The extensions of one file type (empty when the name is unknown)."""
    return FILE_TYPES.get(label, ())
