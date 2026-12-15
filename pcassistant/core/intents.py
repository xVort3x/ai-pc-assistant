"""Intent -> system action table.

Turns phrases like "turn off wifi" or "check for updates" into a row that opens the right
Windows settings page, runs a safe system command, or shows a piece of system information.
"""
from __future__ import annotations

import socket
from dataclasses import dataclass

from .models import ActionType, Kind, Result
from .sysstats import human_uptime, snapshot
from .windows_catalog import CATALOG

SETTINGS_SOURCE = "intents"


@dataclass(frozen=True)
class IntentSpec:
    id: str
    title: str
    subtitle: str
    target: str
    action: ActionType
    keywords: tuple[str, ...]
    glyph: str


def _settings(id: str, title: str, subtitle: str, uri: str, keywords: tuple[str, ...], glyph: str) -> IntentSpec:
    return IntentSpec(id, title, subtitle, uri, ActionType.OPEN_URI, keywords, glyph)


INTENTS: tuple[IntentSpec, ...] = (
    _settings("wifi", "Wi-Fi settings", "Connect, disconnect or turn Wi-Fi on/off", "ms-settings:network-wifi",
              ("wifi", "wi-fi", "wireless", "turn off wifi", "turn on wifi", "connect to wifi", "network settings"), "network"),
    _settings("bluetooth", "Bluetooth settings", "Pair or remove Bluetooth devices", "ms-settings:bluetooth",
              ("bluetooth", "pair headphones", "connect bluetooth", "turn on bluetooth"), "bluetooth"),
    _settings("night_light", "Night light", "Make the screen warmer", "ms-settings:nightlight",
              ("night light", "night mode", "blue light", "warmer screen"), "sun"),
    _settings("focus", "Focus assist", "Turn notifications down or off", "ms-settings:quiethours",
              ("focus assist", "do not disturb", "dnd", "quiet hours", "notifications"), "moon"),
    _settings("display", "Display settings", "Resolution, scale, refresh rate and monitors", "ms-settings:display",
              ("display", "screen resolution", "monitor settings", "scale", "refresh rate", "second monitor"), "desktop"),
    _settings("sound", "Sound settings", "Speakers, microphone and output device", "ms-settings:sound",
              ("sound", "audio settings", "speakers", "output device", "microphone"), "volume"),
    _settings("updates", "Windows Update", "Check for and install updates", "ms-settings:windowsupdate",
              ("check for updates", "windows update", "update windows", "updates"), "refresh"),
    _settings("uninstall", "Uninstall apps", "Remove programs and apps", "ms-settings:appsfeatures",
              ("uninstall", "remove program", "remove app", "apps and features"), "trash"),
    _settings("default_apps", "Default apps", "Choose the default browser, mail app and file handlers",
              "ms-settings:defaultapps", ("default apps", "default browser", "default mail", "file associations"), "gear"),
    _settings("startup", "Startup apps", "Choose what runs when Windows starts", "ms-settings:startupapps",
              ("startup", "start with windows", "boot apps"), "power"),
    _settings("datetime", "Date & time", "Time zone, clock and automatic time", "ms-settings:dateandtime",
              ("date and time", "time zone", "clock", "set time"), "clock"),
    _settings("privacy", "Privacy settings", "Camera, microphone and location permissions", "ms-settings:privacy",
              ("privacy", "camera permissions", "microphone permissions", "location permissions"), "lock"),
    _settings("power", "Power & sleep", "Screen timeout, sleep and battery saver", "ms-settings:powersleep",
              ("power settings", "sleep settings", "screen timeout", "battery saver"), "battery"),
    _settings("personalization", "Personalization", "Wallpaper, theme and colours", "ms-settings:personalization",
              ("wallpaper", "background", "theme", "colors", "personalization"), "image"),
    _settings("taskbar", "Taskbar settings", "Taskbar, system tray and badges", "ms-settings:taskbar",
              ("taskbar", "system tray", "taskbar settings"), "desktop"),
    _settings("storage", "Storage settings", "See what is using disk space", "ms-settings:storagesense",
              ("storage", "disk space", "free up space"), "disk"),
    _settings("mouse", "Mouse settings", "Pointer speed and mouse buttons", "ms-settings:mousetouchpad",
              ("mouse", "pointer speed", "mouse settings"), "mouse"),
    _settings("keyboard", "Keyboard settings", "Key repeat and keyboard layout", "ms-settings:keyboard",
              ("keyboard", "key repeat", "keyboard settings"), "keyboard"),
    _settings("network", "Network status", "Wi-Fi, Ethernet and connection status", "ms-settings:network",
              ("network", "internet", "connection", "network status"), "network"),
    IntentSpec("flush_dns", "Flush DNS cache", "Clear stale DNS entries", "flush_dns", ActionType.SYSTEM_COMMAND,
               ("flush dns", "clear dns", "dns cache"), "refresh"),
    IntentSpec("restart_explorer", "Restart Explorer", "Fix a frozen taskbar or desktop", "restart_explorer",
               ActionType.SYSTEM_COMMAND, ("restart explorer", "restart taskbar", "fix taskbar", "explorer not responding"),
               "refresh"),
    IntentSpec("task_manager", "Task Manager", "See what is using CPU, memory and disk", "task_manager",
               ActionType.SYSTEM_COMMAND, ("task manager", "taskmgr", "processes", "what's using my cpu",
                                           "what is using my memory", "free up memory", "slow pc"), "chart"),
    IntentSpec("battery_report", "Battery report", "Generate a detailed battery health report", "battery_report",
               ActionType.TOOL, ("battery report", "battery health", "battery usage"), "battery"),
)

_CAT_ACTIONS = {"open_uri": ActionType.OPEN_URI, "launch": ActionType.LAUNCH}
INTENTS = INTENTS + tuple(
    IntentSpec(id, title, subtitle, target, _CAT_ACTIONS[action], keywords, glyph)
    for action, target, id, title, subtitle, keywords, glyph in CATALOG
)
_BY_ID = {i.id: i for i in INTENTS}

_IP_WORDS = ("my ip", "ip address", "show ip", "local ip", "what's my ip", "whats my ip")
_UPTIME_WORDS = ("uptime", "how long has this pc been on", "boot time", "how long since boot")


def _phrase_hit(q: str, phrases: tuple[str, ...]) -> bool:
    for phrase in phrases:
        if q == phrase or q.startswith(phrase + " ") or q.endswith(" " + phrase) or f" {phrase} " in q:
            return True
    return False


def local_ip() -> str:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("8.8.8.8", 80))
            return s.getsockname()[0]
    except Exception:
        try:
            return socket.gethostbyname(socket.gethostname())
        except Exception:
            return "unknown"


def _matches(query: str, spec: IntentSpec) -> int:
    from .text import fuzzy_score
    q = query.strip().casefold()
    if not q:
        return 0
    best = 0
    for phrase in (spec.title, *spec.keywords):
        p = phrase.casefold()
        if q == p:
            best = max(best, 200)
        elif p.startswith(q) or q.startswith(p):
            best = max(best, 140)
        elif q in p or p in q:
            best = max(best, 110)
        else:
            s = fuzzy_score(q, p)
            if s is not None and s >= 70:
                best = max(best, int(s))
    return best


def match_intents(query: str) -> list[tuple[int, IntentSpec]]:
    scored = [(_matches(query, spec), spec) for spec in INTENTS]
    return sorted((t for t in scored if t[0] > 0), key=lambda t: -t[0])


def intent_result(spec: IntentSpec, score: float) -> Result:
    kind = Kind.COMMAND if spec.action in (ActionType.OPEN_URI, ActionType.SYSTEM_COMMAND,
                                            ActionType.TOOL, ActionType.LAUNCH) else Kind.INFO
    badge = {ActionType.OPEN_URI: "Settings", ActionType.SYSTEM_COMMAND: "System",
             ActionType.TOOL: "Tool", ActionType.LAUNCH: "System tool"}.get(
        spec.action, "Info")
    # Intents are suggestions, so an exact system-command / app match must still rank above them.
    return Result(title=spec.title, subtitle=spec.subtitle, kind=kind, action=spec.action, target=spec.target,
                  badge=badge, score=score * 0.55, details={"glyph": spec.glyph, "intent": spec.id})


def dynamic_info(query: str) -> list[Result]:
    """Live answers that aren't static settings pages."""
    q = query.strip().casefold()
    if _phrase_hit(q, _IP_WORDS):
        ip = local_ip()
        return [Result(title=f"Your IP address is {ip}", subtitle="Local network address", kind=Kind.INFO,
                       action=ActionType.NOTHING, target=f"ip:{ip}", badge="Info", score=260.0,
                       details={"glyph": "network"})]
    if _phrase_hit(q, _UPTIME_WORDS):
        s = snapshot()
        return [Result(title=f"Uptime: {human_uptime(s.uptime_seconds)}",
                       subtitle="Time since Windows last started", kind=Kind.INFO, action=ActionType.NOTHING,
                       target="uptime", badge="Info", score=260.0, details={"glyph": "clock"})]
    return []


def intents_for(query: str) -> list[Result]:
    out = dynamic_info(query)
    for score, spec in match_intents(query)[:4]:
        out.append(intent_result(spec, float(score)))
    return out
