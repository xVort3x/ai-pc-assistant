"""User settings (JSON in %APPDATA%\\PCAssistant). The Gemini key is DPAPI-protected on Windows.

`backdrop` is legacy: the launcher now paints one flat dark panel, but old settings files may
still contain a value, so it is kept and sanitised for backwards compatibility.
"""
from __future__ import annotations

import base64
import json
import logging
import os
import sys
import threading
import time
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path

log = logging.getLogger(__name__)
TRUSTABLE_SOURCES = ("app_launcher", "recent_apps", "pinned_apps")   # the only plugins that can ever be trusted
DEFAULT_MODEL = "gemini-3.6-flash"
LEGACY_DEFAULT_MODELS = frozenset({"gemini-3.5-flash-lite", "gemini-3.5-flash"})
BACKDROPS = ("glass", "acrylic", "solid")
PREVIEW_BACKENDS = ("auto", "quicklook", "webengine")
THEMES = ("midnight", "graphite", "nord", "ocean", "forest", "iris", "rose", "ember", "light", "sand")
DEFAULT_THEME = "midnight"
TRIGGER_PATTERNS = {}   # dict: "!pattern" -> {"target": str, "name": str, "kind": Kind}


def _max_clip_items() -> int:
    from .clipboard import MAX_ITEMS
    return MAX_ITEMS


def _default_snippets() -> list[dict]:
    from .snippets import default_snippet_dicts
    return default_snippet_dicts()


def _default_triggers() -> dict:
    from .triggers import defaults
    return defaults()


@dataclass
class Settings:
    hotkey: str = "Alt+Space"
    hotkey_alt_space: bool = True           # missing in older files: they get a one-time switch to Alt+Space
    trusted_sources: list[str] = field(default_factory=lambda: list(TRUSTABLE_SOURCES))
    run_at_login: bool = True
    backdrop: str = "glass"
    theme: str = DEFAULT_THEME
    monitor: str = "cursor"                 # "cursor" | "primary"
    ask_ai_enabled: bool = True
    gemini_model: str = DEFAULT_MODEL
    gemini_key_enc: str = ""
    translate_key_enc: str = ""             # a Cloud Translation key: optional, only lifts the free limits
    everything_enabled: bool = True         # Everything is the primary file-search backend
    everything_path: str = ""               # blank = auto-detect es.exe (secondary fallback)
    home_currency: str = "KES"             # bare "100 usd" converts to this
    everything_instance: str = ""           # e.g. "1.5a" for Everything 1.5 alpha
    compact_mode: bool = True               # the small floating launcher; full layout is still available
    sounds_enabled: bool = True             # subtle synthesized UI cues
    animations_enabled: bool = True         # panel slides, row reveals, toast fades
    clipboard_hotkey: str = "Alt+V"         # summon straight to clipboard history
    clipboard_limit: int = _max_clip_items()   # retention: how many clipboard entries are kept
    clipboard_sensitive: list[str] = field(default_factory=list)   # substrings; matching copies are hidden
    clipboard_exclude: list[str] = field(default_factory=list)    # substrings; matching copies are not recorded
    notes_hotkey: str = "Ctrl+Shift+N"     # quick note: a scratchpad you can type in at once
    notes_float: bool = True               # the Notes window floats above the other apps
    notes_geometry: str = ""               # where the Notes window was left ("x,y,w,h")
    notes_encrypt: bool = True             # title and body are DPAPI-encrypted at rest
    trigger_patterns: dict = field(default_factory=_default_triggers)  # "!pattern" -> {"target": str, "name": str}
    app_shortcuts: list[dict] = field(default_factory=list)     # [{name, target, hotkey}]
    snippets: list[dict] = field(default_factory=lambda: _default_snippets())  # [{trigger, value, label}]
    expand_snippets_globally: bool = False  # opt-in: needs a global keyboard hook
    preview_backend: str = "auto"           # "auto" | "quicklook" | "webengine" (which previewer to use)
    gist_token: str = ""                    # a GitHub token for the snippet sync (kept in the settings file)
    gist_id: str = ""                       # the gist the snippets live in
    own_index_folders: list[str] = field(default_factory=list)  # extra folders the own index walks
    index_exclusions: list[str] = field(default_factory=list)   # path fragments the own index never walks
    digup_enabled: bool = True              # content search via DigUp ("dig:" queries); off = plugin stays silent
    digup_path: str = ""                    # blank = auto-detect DigUp's digup.exe helper
    digup_folders: list[str] = field(default_factory=list)  # blank = mirror the folders chosen inside DigUp
    digup_index: str = ""                   # blank = DigUp's default index folder (%LOCALAPPDATA%\DigUp\index)

    def sanitized(self) -> "Settings":
        from .hotkeys import HotkeyError, normalize, parse_hotkey
        from .shortcuts import shortcuts_from
        from .snippets import snippets_from

        self.trusted_sources = [s for s in self.trusted_sources if s in TRUSTABLE_SOURCES]
        if self.backdrop not in BACKDROPS:
            self.backdrop = "glass"
        if self.theme not in THEMES:
            self.theme = DEFAULT_THEME
        if self.monitor not in ("cursor", "primary"):
            self.monitor = "cursor"
        self.gemini_model = self.gemini_model.strip() or DEFAULT_MODEL
        if self.gemini_model in LEGACY_DEFAULT_MODELS:      # upgrade old default installs
            self.gemini_model = DEFAULT_MODEL
        try:
            self.clipboard_hotkey = normalize(self.clipboard_hotkey.strip())
            parse_hotkey(self.clipboard_hotkey)
        except HotkeyError:
            self.clipboard_hotkey = "Alt+V"
        try:
            self.notes_hotkey = normalize(self.notes_hotkey.strip())
            parse_hotkey(self.notes_hotkey)
        except HotkeyError:
            self.notes_hotkey = "Ctrl+Shift+N"
        self.app_shortcuts = [s.to_dict() for s in shortcuts_from(self.app_shortcuts)]
        self.snippets = [s.to_dict() for s in snippets_from(self.snippets)]
        if self.preview_backend == "builtin":          # legacy value: the built-in preview is now WebEngine
            self.preview_backend = "webengine"
        if self.preview_backend not in PREVIEW_BACKENDS:
            self.preview_backend = "auto"
        # Sanitize trigger patterns: one spelling per pattern, and no row without a target.
        # A settings file written before patterns existed has no key, so it keeps the defaults.
        from .triggers import patterns as _patterns
        self.trigger_patterns = _patterns(self.trigger_patterns)
        # Clipboard retention and the two filter lists must be lists of strings.
        try:
            self.clipboard_limit = max(1, int(self.clipboard_limit))
        except (TypeError, ValueError):
            self.clipboard_limit = _max_clip_items()
        for name in ("clipboard_sensitive", "clipboard_exclude"):
            val = getattr(self, name)
            if not isinstance(val, list):
                val = []
            setattr(self, name, [str(x) for x in val if str(x).strip()])
        if not isinstance(self.index_exclusions, list):
            self.index_exclusions = []
        self.index_exclusions = [str(x).strip() for x in self.index_exclusions if str(x).strip()]
        if not isinstance(self.digup_folders, list):
            self.digup_folders = []
        self.digup_folders = [str(x).strip() for x in self.digup_folders if str(x).strip()]
        self.digup_path = str(self.digup_path or "").strip()
        self.digup_index = str(self.digup_index or "").strip()
        return self


# ---- secrets -------------------------------------------------------------
def _dpapi(data: bytes, protect: bool) -> bytes:
    import ctypes
    from ctypes import wintypes

    class Blob(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

    crypt32, kernel32 = ctypes.windll.crypt32, ctypes.windll.kernel32  # type: ignore[attr-defined]
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    buf = ctypes.create_string_buffer(data, len(data))
    inb = Blob(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
    out = Blob()
    fn = crypt32.CryptProtectData if protect else crypt32.CryptUnprotectData
    args = (ctypes.byref(inb), None, None, None, None, 0, ctypes.byref(out)) if protect else \
           (ctypes.byref(inb), None, None, None, None, 0, ctypes.byref(out))
    if not fn(*args):
        raise OSError("DPAPI call failed")
    try:
        return ctypes.string_at(out.pbData, out.cbData)
    finally:
        kernel32.LocalFree(ctypes.cast(out.pbData, ctypes.c_void_p))


def protect_secret(text: str) -> str:
    if not text:
        return ""
    if sys.platform == "win32":
        try:
            enc = "dpapi:" + base64.b64encode(_dpapi(text.encode(), True)).decode()
            if unprotect_secret(enc) == text:          # never store something we can't read back
                return enc
        except Exception:
            log.exception("DPAPI unavailable; storing key unencrypted in the per-user settings file")
    return "plain:" + base64.b64encode(text.encode()).decode()


def unprotect_secret(blob: str) -> str:
    try:
        if blob.startswith("dpapi:"):
            return _dpapi(base64.b64decode(blob[6:]), False).decode()
        if blob.startswith("plain:"):
            return base64.b64decode(blob[6:]).decode()
    except Exception:
        log.exception("couldn't read stored secret")
    return ""


# ---- store ---------------------------------------------------------------
class SettingsStore:
    def __init__(self, path: Path | None = None):
        self.path = path
        self._lock = threading.RLock()
        self.value = Settings()
        if path and path.exists():
            try:
                raw = json.loads(path.read_text(encoding="utf-8"))
                if "everything_enabled" not in raw:
                    # Upgrade: Everything is now the primary name-search backend.
                    raw["everything_enabled"] = True
                if not raw.get("hotkey_alt_space"):
                    # One-time upgrade: the launcher now opens with Alt+Space. After the next save
                    # the marker is stored, so a hotkey chosen later in Settings is never overridden.
                    raw["hotkey"] = "Alt+Space"
                known = {f.name for f in fields(Settings)}
                self.value = Settings(**{k: v for k, v in raw.items() if k in known})
            except Exception:
                log.exception("settings unreadable; using defaults")
        self.value.sanitized()

    def save(self) -> None:
        if not self.path:
            return
        with self._lock:
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(asdict(self.value.sanitized()), indent=1), encoding="utf-8")
            self._replace(tmp)

    def _replace(self, tmp: Path) -> None:
        """Swap the new file in. Windows scanners sometimes hold the old one for a moment."""
        for attempt in range(6):
            try:
                os.replace(tmp, self.path)
                return
            except PermissionError:
                if attempt == 5:
                    raise
                time.sleep(0.05 * (attempt + 1))

    def update(self, new: Settings) -> None:
        with self._lock:
            self.value = new.sanitized()
            self.save()

    # API key helpers: env var wins so power users can avoid storing it at all
    def api_key(self) -> str:
        return os.environ.get("GEMINI_API_KEY", "").strip() or unprotect_secret(self.value.gemini_key_enc)

    def set_api_key(self, key: str) -> None:
        self.value.gemini_key_enc = protect_secret(key.strip())

    def translate_key(self) -> str:
        """The Cloud Translation key, if one was given (the free endpoint needs none)."""
        return os.environ.get("GOOGLE_TRANSLATE_API_KEY", "").strip() \
            or unprotect_secret(self.value.translate_key_enc)

    def set_translate_key(self, key: str) -> None:
        self.value.translate_key_enc = protect_secret(key.strip())
