"""The volume, the mute switch and the audio output devices.

`volume 60` sets the level, `volume up` / `down` step it, `mute` toggles the
sound, and `audio` lists the output devices so another one can be selected.
"""
from __future__ import annotations

import re

from ..core.audio import AudioDevice, get_volume, is_muted, list_devices, set_volume
from ..core.models import ActionType, Kind, Result, SearchContext
from ..core.plugin_api import Plugin

_VOLUME = re.compile(r"^\s*(?:set\s+)?volume\s+(?P<n>\d{1,3})\s*%?\s*$", re.I)
_STEP = re.compile(r"^\s*volume\s+(?P<dir>up|down|raise|lower|quieter|louder)\s*$", re.I)
_MUTE = re.compile(r"^\s*(?P<what>mute|unmute|silence|sound on|sound off)\s*$", re.I)
_AUDIO = re.compile(r"^\s*(?:audio|output device|sound device|speakers|switch audio)\b\s*(?P<q>.*)$", re.I)


class AudioControlPlugin(Plugin):
    """Volume and output-device control."""

    name = "audio_control"

    def search(self, query: str, ctx: SearchContext) -> list[Result]:
        q = (query or "").strip()
        if not q:
            return []

        m = _VOLUME.match(q)
        if m:
            level = max(0, min(100, int(m.group("n"))))
            current = get_volume()
            return [Result(title=f"Set the volume to {level}%",
                           subtitle=f"It is currently {current}% · press Enter to change it",
                           kind=Kind.COMMAND, action=ActionType.SET_VOLUME, target=str(level),
                           badge="Audio", score=900.0,
                           details={"glyph": "volume_up", "level": level})]

        m = _STEP.match(q)
        if m:
            step = 10 if m.group("dir").lower() in ("up", "raise", "louder") else -10
            current = get_volume()
            level = max(0, min(100, current + step))
            return [Result(title=f"Turn the volume {'up' if step > 0 else 'down'} to {level}%",
                           subtitle=f"It is currently {current}%",
                           kind=Kind.COMMAND, action=ActionType.SET_VOLUME, target=str(level),
                           badge="Audio", score=900.0,
                           details={"glyph": "volume_up" if step > 0 else "volume_down", "level": level})]

        m = _MUTE.match(q)
        if m:
            what = m.group("what").lower()
            muted = is_muted()
            if what in ("unmute", "sound on"):
                muted = False
            elif what in ("mute", "silence", "sound off"):
                muted = True
            else:
                muted = not muted
            return [Result(title="Unmute the sound" if muted else "Mute the sound",
                           subtitle="It is currently " + ("muted" if is_muted() else "not muted"),
                           kind=Kind.COMMAND, action=ActionType.SET_VOLUME, target="mute" if muted else "unmute",
                           badge="Audio", score=900.0,
                           details={"glyph": "mute", "muted": muted})]

        m = _AUDIO.match(q)
        if m:
            needle = m.group("q").strip().casefold()
            devices = list_devices()
            if not devices:
                return [Result(title="No audio devices were found",
                               subtitle="This needs a working sound card",
                               kind=Kind.INFO, action=ActionType.NOTHING, target="audio:none",
                               score=700.0, details={"glyph": "volume"})]
            picked: list[AudioDevice] = []
            for d in devices:
                if not needle or needle in d.name.casefold():
                    picked.append(d)
            if not picked:
                return [Result(title="No audio device matches that",
                               subtitle=" · ".join(d.name for d in devices[:4]),
                               kind=Kind.INFO, action=ActionType.NOTHING, target="audio:none",
                               score=700.0, details={"glyph": "volume"})]
            out = []
            for i, d in enumerate(picked[:8]):
                subtitle = "The current output device" if d.is_default else "Press Enter to make it the output"
                out.append(Result(title=d.name, subtitle=subtitle, kind=Kind.COMMAND,
                                  action=ActionType.SWITCH_AUDIO, target=d.id,
                                  badge="Audio", score=900.0 - i * 0.1,
                                  details={"glyph": "volume", "device": d.name,
                                           "is_default": d.is_default}))
            return out
        return []
