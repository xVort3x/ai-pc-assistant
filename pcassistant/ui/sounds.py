"""Tiny synthesized UI sounds. No audio files ship with the launcher.

Each cue is a short sine blip (40–200 ms) written once to the temp folder and played through
``QSoundEffect``, which mixes cues instead of cutting the previous one short. The palette stays quiet:
a small bubble that glides up when the launcher opens and down when it closes, a soft thump for each
character typed, and very short ticks for copy/launch/error/timer events.
"""
from __future__ import annotations

import array
import io
import logging
import math
import os
import random
import sys
import tempfile
import wave

SR = 22050
log = logging.getLogger(__name__)
_CACHE: dict[str, bytes] = {}
_DIR = ""
_CHECKED: set[tuple[str, str]] = set()      # cue files already compared with what this version makes
SOUND_NAMES = frozenset({"open", "close", "copy", "launch", "error", "tick", "timer", "type", "erase"})
_TYPE_VARIANTS = ("type", "type_b", "type_c")  # three slightly different thumps, used in turn
_THUMPS = _TYPE_VARIANTS + ("erase",)           # the keystroke cues: played by the system player on Windows
_VOICES = {"type": 6, "open": 2, "close": 2}   # enough voices that fast repeats never cut each other


def _tone(freq: float, ms: int, amp: float = 0.13) -> list[int]:
    n = max(1, int(SR * ms / 1000))
    attack, release = max(1, int(SR * 0.004)), max(1, int(SR * 0.020))
    out: list[int] = []
    for i in range(n):
        if i < attack:
            env = i / attack
        elif i > n - release:
            env = max(0.0, (n - i) / release)
        else:
            env = 1.0
        # A touch of second harmonic makes the blip feel rounder instead of piercing.
        v = math.sin(2 * math.pi * freq * i / SR) + 0.18 * math.sin(4 * math.pi * freq * i / SR)
        out.append(int(max(-1.0, min(1.0, v * env * amp)) * 32767))
    return out


def _gap(ms: int) -> list[int]:
    return [0] * max(1, int(SR * ms / 1000))


def _bubble(f_start: float, f_end: float, ms: int, amp: float = 0.13,
            decay_ms: float = 40.0, glide_ms: float = 30.0) -> list[int]:
    """A little bubble: a pure tone whose pitch glides (fast at first, then settling) as it fades.

    Gliding up sounds like a bubble forming ("bloop"), gliding down like it sinking back ("blup").
    """
    n = max(1, int(SR * ms / 1000))
    attack, release = max(1, int(SR * 0.003)), max(1, int(SR * 0.018))
    span = 1.0 - math.exp(-ms / glide_ms)
    out: list[int] = []
    phase = 0.0
    for i in range(n):
        t = i * 1000.0 / SR                                    # milliseconds
        freq = f_start + (f_end - f_start) * (1.0 - math.exp(-t / glide_ms)) / span
        phase += 2 * math.pi * freq / SR
        env = math.exp(-t / decay_ms)
        if i < attack:
            env *= i / attack
        elif i > n - release:
            env *= max(0.0, (n - i) / release)
        v = math.sin(phase) + 0.12 * math.sin(2 * phase)
        out.append(int(max(-1.0, min(1.0, v * env * amp)) * 32767))
    return out


def _thump(f_start: float, f_end: float, ms: int, seed: int, amp: float = 0.55) -> list[int]:
    """A soft key thump: a low tone that drops in pitch and dies away, with a faint tap on top."""
    rng = random.Random(seed)                                  # fixed seed: the same thump every run
    n = max(1, int(SR * ms / 1000))
    attack, release = max(1, int(SR * 0.0008)), max(1, int(SR * 0.012))
    out: list[int] = []
    phase = softened = 0.0
    for i in range(n):
        t = i * 1000.0 / SR
        freq = f_end + (f_start - f_end) * math.exp(-t / 9.0)
        phase += 2 * math.pi * freq / SR
        softened += 0.35 * (rng.uniform(-1.0, 1.0) - softened)  # low-passed noise: a fingertip, not a hiss
        v = (math.sin(phase) + 0.30 * math.sin(2 * phase)) * math.exp(-t / 26.0) \
            + 0.70 * softened * math.exp(-t / 2.2)
        env = min(1.0, i / attack)
        if i > n - release:
            env *= max(0.0, (n - i) / release)
        out.append(int(max(-1.0, min(1.0, v * env * amp)) * 32767))
    return out


def _wav(samples: list[int]) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(array.array("h", samples).tobytes())
    return buf.getvalue()


def _build() -> None:
    if _CACHE:
        return
    _CACHE.update({
        "open": _wav(_bubble(470, 1050, 105, 0.13, decay_ms=42, glide_ms=30)),
        "close": _wav(_bubble(1000, 420, 95, 0.11, decay_ms=36, glide_ms=28)),
        # Fundamentals sit at 140-200 Hz so laptop speakers can still play them; the 2nd harmonic and
        # the tap carry the rest. Clearly audible, but short and round rather than a click.
        "type": _wav(_thump(330, 150, 80, seed=1)),
        "type_b": _wav(_thump(310, 140, 78, seed=2)),
        "type_c": _wav(_thump(350, 160, 76, seed=3)),
        "erase": _wav(_thump(290, 125, 84, seed=4, amp=0.15)),      # a touch lower: something just went
        "copy": _wav(_tone(1046.50, 26, 0.11)),
        "launch": _wav(_tone(659.25, 38) + _gap(5) + _tone(987.77, 48)),
        "error": _wav(_tone(233.08, 75, 0.15) + _gap(18) + _tone(196.00, 95, 0.14)),
        "tick": _wav(_tone(1567.98, 16, 0.09)),
        "timer": _wav(_tone(880.00, 65, 0.15) + _gap(40) + _tone(880.00, 65, 0.15)
                      + _gap(40) + _tone(880.00, 90, 0.15)),
    })


def _winsound():
    """Windows' own sound player, or None elsewhere.  A function so tests can swap in a fake."""
    if sys.platform != "win32":
        return None
    try:
        import winsound
        return winsound
    except ImportError:
        return None


def wav_bytes(name: str) -> bytes:
    """The WAV payload for a cue (also used by tests; raises KeyError for unknown names)."""
    _build()
    return _CACHE[name]


class SoundPlayer:
    """Plays the synthesized cues; silently does nothing when disabled."""

    def __init__(self, enabled: bool = True):
        self.enabled = enabled
        self._typed = 0                  # how many thumps so far (picks the variant)
        self._effects: dict[str, list] = {}
        self._voice: dict[str, int] = {}
        self._warned: set[str] = set()   # cues already reported as unplayable (once is enough)
        if enabled:
            self._write_files()
            self._preload()

    @staticmethod
    def _path(name: str) -> str:
        global _DIR
        _build()
        if not _DIR:
            _DIR = os.path.join(tempfile.gettempdir(), "pcassistant_sounds")
            os.makedirs(_DIR, exist_ok=True)
        path = os.path.join(_DIR, f"{name}.wav")
        if (_DIR, name) in _CHECKED:
            return path
        try:
            with open(path, "rb") as f:
                current = f.read()
        except OSError:
            current = None
        if current != _CACHE[name]:           # missing, or left over from an older version of the cue
            with open(path, "wb") as f:
                f.write(_CACHE[name])
        _CHECKED.add((_DIR, name))
        return path

    def _write_files(self) -> None:
        """Put every cue on disk now: the system player plays from files."""
        try:
            for name in SOUND_NAMES | set(_TYPE_VARIANTS):
                self._path(name)
        except OSError:
            log.warning("could not write the sound files to the temp folder", exc_info=True)

    def _preload(self) -> None:
        """Build every cue once so the first open/keystroke is not silent while a file loads."""
        try:
            from PySide6.QtCore import QCoreApplication
            if QCoreApplication.instance() is None:
                return
            for name in SOUND_NAMES | set(_TYPE_VARIANTS):
                self._effects[name] = self._make_voices(name)
        except Exception:
            self._effects.clear()

    def _make_voices(self, name: str) -> list:
        from PySide6.QtCore import QUrl
        from PySide6.QtMultimedia import QSoundEffect
        voices = []
        for _ in range(_VOICES.get(name, 1)):
            effect = QSoundEffect()
            effect.setSource(QUrl.fromLocalFile(self._path(name)))
            voices.append(effect)
        return voices

    def play(self, name: str) -> None:
        if not self.enabled or name not in SOUND_NAMES:
            return
        if name == "type":
            name = _TYPE_VARIANTS[self._typed % len(_TYPE_VARIANTS)]    # rotate so it never sounds mechanical
            self._typed += 1
        self._emit(name)

    def _play_with_winsound(self, name: str) -> bool:
        """Play a cue through Windows' own player.  False when that is not available.

        It needs no audio-backend start-up and cannot be left half loaded; a new cue simply replaces
        the one still ringing, which is what you want for keystrokes.
        """
        ws = _winsound()
        if ws is None:
            return False
        try:
            ws.PlaySound(self._path(name), ws.SND_FILENAME | ws.SND_ASYNC | ws.SND_NODEFAULT)
            return True
        except Exception:
            if name not in self._warned:
                self._warned.add(name)
                log.warning("the system player could not play %s", name, exc_info=True)
            return False

    def _ready(self, effect, name: str) -> bool:
        """True when a QSoundEffect has finished loading (a half-loaded one plays nothing)."""
        try:
            from PySide6.QtMultimedia import QSoundEffect
            status = effect.status()
            if status == QSoundEffect.Status.Error and name not in self._warned:
                self._warned.add(name)
                log.warning("the sound %s could not be loaded", name)
            return status == QSoundEffect.Status.Ready
        except Exception:
            return True

    def _emit(self, name: str) -> None:
        if name in _THUMPS and self._play_with_winsound(name):
            return
        try:
            voices = self._effects.get(name)
            if not voices:
                voices = self._effects[name] = self._make_voices(name)
            i = self._voice.get(name, 0) % len(voices)
            self._voice[name] = i + 1
            if not self._ready(voices[i], name) and self._play_with_winsound(name):
                return                       # still loading, or broken: do not lose the cue
            voices[i].play()
        except Exception:
            log.exception("could not play %s", name)
