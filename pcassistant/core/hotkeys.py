"""Hotkey spec parsing ("Ctrl+Alt+Space" -> Win32 modifiers + virtual key). Qt-free."""
from __future__ import annotations

MOD_ALT, MOD_CONTROL, MOD_SHIFT, MOD_WIN = 0x1, 0x2, 0x4, 0x8
_MODS = {"alt": MOD_ALT, "ctrl": MOD_CONTROL, "control": MOD_CONTROL, "shift": MOD_SHIFT,
         "win": MOD_WIN, "meta": MOD_WIN, "super": MOD_WIN}
_NAMED = {"space": 0x20, "tab": 0x09, "enter": 0x0D, "return": 0x0D, "esc": 0x1B, "escape": 0x1B,
          "backspace": 0x08, "insert": 0x2D, "delete": 0x2E, "home": 0x24, "end": 0x23,
          "pgup": 0x21, "pageup": 0x21, "pgdown": 0x22, "pagedown": 0x22,
          "left": 0x25, "up": 0x26, "right": 0x27, "down": 0x28, "`": 0xC0, "~": 0xC0}
_RESERVED = {(MOD_ALT, 0x73), (MOD_ALT, 0x09), (MOD_CONTROL, 0x1B), (MOD_WIN, 0x4C)}  # Alt+F4, Alt+Tab, Ctrl+Esc, Win+L


class HotkeyError(ValueError):
    pass


def parse_hotkey(spec: str) -> tuple[int, int]:
    """-> (modifiers, vk). Raises HotkeyError with a user-readable message."""
    parts = [p.strip() for p in spec.replace(" ", "").split("+") if p.strip()]
    if not parts:
        raise HotkeyError("Press a key combination.")
    key, mods = parts[-1].lower(), 0
    for m in parts[:-1]:
        if m.lower() not in _MODS:
            raise HotkeyError(f"Unknown modifier “{m}”.")
        mods |= _MODS[m.lower()]
    if key in _MODS:
        raise HotkeyError("Add a normal key after the modifiers.")
    if key.startswith("f") and key[1:].isdigit() and 1 <= int(key[1:]) <= 24:
        vk = 0x6F + int(key[1:])
        f_key = True
    elif len(key) == 1 and key.isascii() and key.isalnum():
        vk, f_key = ord(key.upper()), False
    elif key in _NAMED:
        vk, f_key = _NAMED[key], False
    else:
        raise HotkeyError(f"“{parts[-1]}” isn't a supported key.")
    if not mods and not f_key:
        raise HotkeyError("Use at least one modifier (Ctrl, Alt, Shift or Win) with that key, or an F-key on its own.")
    if (mods, vk) in _RESERVED:
        raise HotkeyError("Windows reserves that combination.")
    return mods, vk


def normalize(spec: str) -> str:
    mods, _vk = parse_hotkey(spec)
    key = [p for p in spec.replace(" ", "").split("+") if p][-1]
    names = [("Ctrl", MOD_CONTROL), ("Alt", MOD_ALT), ("Shift", MOD_SHIFT), ("Win", MOD_WIN)]
    return "+".join([n for n, f in names if mods & f] + [key if len(key) > 1 and not key.lower().startswith("f") else key.capitalize() if len(key) > 1 else key.upper()])
