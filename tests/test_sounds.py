"""The synthesized cues: valid, short, quiet, click-free, glide the right way, and never stale on disk."""
from __future__ import annotations

import array
import io
import os
import wave

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from pcassistant.ui import sounds  # noqa: E402

ALL_CUES = sorted(sounds.SOUND_NAMES) + ["type_b", "type_c"]


def _samples(name: str) -> array.array:
    with wave.open(io.BytesIO(sounds.wav_bytes(name))) as w:
        assert (w.getnchannels(), w.getsampwidth(), w.getframerate()) == (1, 2, sounds.SR)
        data = array.array("h")
        data.frombytes(w.readframes(w.getnframes()))
    return data


def _crossings(samples: array.array, start_ms: int, end_ms: int) -> int:
    """Zero crossings in a window: twice the pitch, in cycles per second times the window length."""
    a, b = int(sounds.SR * start_ms / 1000), int(sounds.SR * end_ms / 1000)
    window = samples[a:b]
    return sum(1 for x, y in zip(window, window[1:]) if (x < 0) != (y < 0))


@pytest.mark.parametrize("name", ALL_CUES)
def test_every_cue_is_short_quiet_and_click_free(name):
    s = _samples(name)
    assert len(s) / sounds.SR <= 0.35
    limit = 0.75 if name.startswith("type") else 0.25      # the typing thump is meant to be heard
    assert max(abs(x) for x in s) < limit * 32767
    assert abs(s[0]) < 800 and abs(s[-1]) < 800          # starts and ends in silence: no click


def test_the_open_bubble_glides_up_and_the_close_bubble_glides_down():
    opening, closing = _samples("open"), _samples("close")
    assert _crossings(opening, 70, 100) > _crossings(opening, 5, 35) * 1.2
    assert _crossings(closing, 5, 35) > _crossings(closing, 60, 90) * 1.2


@pytest.mark.parametrize("name", list(sounds._TYPE_VARIANTS))
def test_the_thump_is_clearly_audible(name):
    s = _samples(name)
    rms = (sum(x * x for x in s) / len(s)) ** 0.5 / 32767
    assert max(abs(x) for x in s) > 0.30 * 32767
    assert rms > 0.07


def test_the_thumps_are_slightly_different_from_each_other():
    assert len({sounds.wav_bytes(n) for n in sounds._TYPE_VARIANTS}) == 3


def test_a_cue_left_over_from_an_older_version_is_replaced(monkeypatch, tmp_path):
    monkeypatch.setattr(sounds, "_DIR", str(tmp_path))
    (tmp_path / "open.wav").write_bytes(b"old tones")
    path = sounds.SoundPlayer._path("open")
    with open(path, "rb") as f:
        assert f.read() == sounds.wav_bytes("open")


class _Recorder:
    def __init__(self):
        self.played: list[str] = []

    def __call__(self, name: str) -> None:
        self.played.append(name)


def test_typing_rotates_through_the_thumps(monkeypatch):
    player = sounds.SoundPlayer(True)
    recorder = _Recorder()
    monkeypatch.setattr(player, "_emit", recorder)
    for _ in range(4):
        player.play("type")
    assert recorder.played == ["type", "type_b", "type_c", "type"]


def test_typing_still_sounds_while_the_open_bubble_is_playing(monkeypatch):
    player = sounds.SoundPlayer(True)
    recorder = _Recorder()
    monkeypatch.setattr(player, "_emit", recorder)
    player.play("open")
    player.play("type")                    # mixed, not suppressed and not cutting the bubble short
    player.play("close")
    assert recorder.played == ["open", "type", "close"]


def test_a_muted_player_stays_silent(monkeypatch):
    player = sounds.SoundPlayer(False)
    recorder = _Recorder()
    monkeypatch.setattr(player, "_emit", recorder)
    player.play("type")
    player.play("open")
    assert recorder.played == []
