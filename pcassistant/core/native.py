"""The optional Rust core (`rust/pcassistant_core`), loaded with ctypes.

Python stays the source of truth: the language tables and every decision live in
`docpreview`, and the Rust library only runs the loop faster. When the library is not
built (a fresh clone, a machine without a Rust toolchain, a platform we never compiled
for), `available()` is False and the caller keeps its pure-Python path.

Build it with:

    cargo build --release --manifest-path rust/pcassistant_core/Cargo.toml

Set `PCASSISTANT_NATIVE` to a library path to use a specific build.
"""
from __future__ import annotations

import ctypes
import os
import sys
from pathlib import Path

_NAME = "pcassistant_core.dll" if sys.platform == "win32" else "libpcassistant_core.so"
_lib: ctypes.CDLL | None = None
_tried = False


def _candidates() -> list[Path]:
    env = os.environ.get("PCASSISTANT_NATIVE", "").strip()
    if env:
        return [Path(env)]
    root = Path(__file__).resolve().parents[2]           # the project root
    return [root / "rust" / "pcassistant_core" / "target" / "release" / _NAME,
            root / "rust" / "pcassistant_core" / "target" / "debug" / _NAME,
            Path(__file__).resolve().parent / _NAME]


def load() -> ctypes.CDLL | None:
    """The loaded library, or None. Loaded once."""
    global _lib, _tried
    if _tried:
        return _lib
    _tried = True
    for path in _candidates():
        try:
            if not path.exists():
                continue
            lib = ctypes.CDLL(str(path))
            lib.hl_code.restype = ctypes.c_size_t
            lib.hl_code.argtypes = [ctypes.c_char_p, ctypes.c_size_t,
                                    ctypes.c_char_p, ctypes.c_size_t,
                                    ctypes.c_char_p, ctypes.c_size_t,
                                    ctypes.c_char_p, ctypes.c_size_t,
                                    ctypes.c_void_p, ctypes.c_size_t]
            _lib = lib
            return _lib
        except OSError:
            continue
    return None


def available() -> bool:
    return load() is not None


def highlight_code(text: str, ext: str, family: str, keywords: str) -> str | None:
    """The Rust tokenizer's HTML, or None when the library isn't there."""
    lib = load()
    if lib is None:
        return None
    data = text.encode("utf-8")
    ext_b, fam_b, kw_b = ext.encode("utf-8"), family.encode("utf-8"), keywords.encode("utf-8")
    args = (data, len(data), ext_b, len(ext_b), fam_b, len(fam_b), kw_b, len(kw_b))
    needed = lib.hl_code(*args, None, 0)
    if not needed:
        return ""
    buf = ctypes.create_string_buffer(needed)
    written = lib.hl_code(*args, buf, needed)
    if written > needed:
        return None
    return buf.raw[:written].decode("utf-8", "replace")
