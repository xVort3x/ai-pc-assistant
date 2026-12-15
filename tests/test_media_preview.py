"""Ctrl+Q on a video or audio file: what the preview describes, the native player, and the window around it."""
from __future__ import annotations

import math
import os
import struct
import time
import wave
from dataclasses import replace

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from pcassistant.core.models import ActionType, Kind, Mode, Result  # noqa: E402
from pcassistant.core.preview import build_preview, is_media_file  # noqa: E402
from pcassistant.ui import theme  # noqa: E402


# ---------------------------------------------------------------- helpers
def make_wav(path, seconds: float = 2.0, rate: int = 8000):
    """A real, playable tone, generated here so the tests need no media files."""
    with wave.open(str(path), "wb") as out:
        out.setnchannels(1); out.setsampwidth(2); out.setframerate(rate)
        out.writeframes(b"".join(struct.pack("<h", int(6000 * math.sin(2 * math.pi * 440 * i / rate)))
                                 for i in range(int(rate * seconds))))
    return path


def make_junk(path, suffix_bytes: bytes = b"this is not really a video "):
    path.write_bytes(suffix_bytes * 40)
    return path


def file_result(path) -> Result:
    return Result(title=os.path.basename(str(path)), kind=Kind.FILE, action=ActionType.OPEN_PATH, target=str(path))


def wait_until(condition, timeout: float = 5.0) -> bool:
    """Run the Qt event loop until the condition holds (the player works asynchronously)."""
    from PySide6.QtCore import QEventLoop
    from PySide6.QtWidgets import QApplication
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        QApplication.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 25)
        if condition():
            return True
        time.sleep(0.01)
    return bool(condition())


# ---------------------------------------------------------------- what the preview describes (no Qt)
@pytest.mark.parametrize("name,kind", [
    ("clip.mp4", "video"), ("clip.mkv", "video"), ("clip.webm", "video"), ("clip.mov", "video"),
    ("song.mp3", "audio"), ("song.flac", "audio"), ("song.wav", "audio"), ("song.m4a", "audio"),
])
def test_video_and_audio_files_get_their_own_preview_kind(tmp_path, name, kind):
    path = tmp_path / name
    path.write_bytes(b"\x00" * 64)
    data = build_preview(str(path))
    assert data is not None and data.kind == kind
    assert data.title == name
    assert data.html                                   # the document shown when no player is available


def test_typescript_is_not_mistaken_for_a_transport_stream(tmp_path):
    path = tmp_path / "app.ts"
    path.write_text("export const answer: number = 42;\n", encoding="utf-8")
    assert not is_media_file(str(path), "ts")
    data = build_preview(str(path))
    assert data is not None and data.kind == "text"


def test_a_real_transport_stream_with_the_ts_extension_is_video(tmp_path):
    path = tmp_path / "recording.ts"
    packet = bytes([0x47]) + bytes(187)
    path.write_bytes(packet * 3)                       # every 188-byte packet starts with the sync byte 0x47
    assert is_media_file(str(path), "ts")
    assert build_preview(str(path)).kind == "video"


def test_is_media_file_is_false_for_other_files_and_missing_paths(tmp_path):
    assert not is_media_file(str(tmp_path / "notes.txt"), "txt")
    assert not is_media_file(str(tmp_path / "gone.ts"), "ts")
    assert is_media_file(str(tmp_path / "anything.mp4"), "mp4")


def test_a_missing_media_file_has_no_preview(tmp_path):
    assert build_preview(str(tmp_path / "gone.mp4")) is None


# ---------------------------------------------------------------- the player
@pytest.fixture(scope="module")
def qapp():
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication
    from pcassistant.ui.widgets import clear_caches
    app = QApplication.instance() or QApplication([])
    yield app
    clear_caches()


@pytest.fixture
def player_module(qapp):
    pytest.importorskip("PySide6.QtMultimedia")
    from pcassistant.ui import media_player
    media_player._state.update(volume=0.8, muted=False)      # every test starts from the defaults
    yield media_player
    media_player._state.update(volume=0.8, muted=False)


def test_format_time(player_module):
    assert player_module.format_time(0) == "0:00"
    assert player_module.format_time(65_000) == "1:05"
    assert player_module.format_time(3_723_000) == "1:02:03"
    assert player_module.format_time(-40) == "0:00"


def test_the_player_plays_audio_and_reports_its_length(player_module, tmp_path):
    lengths: list[int] = []
    view = player_module.MediaPlayerView(str(make_wav(tmp_path / "tone.wav")), video=False)
    view.duration_known.connect(lengths.append)
    view.resize(520, 300); view.show()
    try:
        assert wait_until(lambda: view._duration > 0)
        assert 1800 <= view._duration <= 2200
        assert view.error_text == ""
        assert view.time_label.text().split(" / ")[1] in ("0:01", "0:02")      # a 2 s clip
        assert wait_until(view.is_playing)              # it starts by itself, like Quick Look
    finally:
        view.shutdown()


def test_play_pause_and_seek(player_module, tmp_path):
    view = player_module.MediaPlayerView(str(make_wav(tmp_path / "tone.wav", seconds=6.0)), video=False)
    view.resize(520, 300); view.show()
    try:
        assert wait_until(lambda: view.is_playing() and view._duration > 0)
        view.toggle()
        assert wait_until(lambda: not view.is_playing())
        view.toggle()
        assert wait_until(view.is_playing)
        view.toggle()
        assert wait_until(lambda: not view.is_playing())

        before = view.player.position()
        view.seek_by(2000)
        assert wait_until(lambda: view.player.position() >= before + 1800)
        view.seek_by(-10_000_000)                        # never before the start...
        assert wait_until(lambda: view.player.position() <= 100)
        view.seek_by(10_000_000)                         # ...or past the end
        assert wait_until(lambda: view.player.position() >= view._duration - 100)
        assert view.player.position() <= view._duration
    finally:
        view.shutdown()


def test_volume_and_mute_carry_over_to_the_next_clip(player_module, tmp_path):
    wav = str(make_wav(tmp_path / "tone.wav"))
    first = player_module.MediaPlayerView(wav, video=False)
    try:
        first.volume.setValue(35)
        first.toggle_mute()
        assert first.audio.isMuted()
    finally:
        first.shutdown()
    second = player_module.MediaPlayerView(wav, video=False)
    try:
        assert second.audio.isMuted()
        assert second.volume.value() == 35
        second.volume.setValue(60)                       # moving the volume up un-mutes
        assert not second.audio.isMuted()
    finally:
        second.shutdown()


def test_a_file_that_cannot_be_played_says_so_and_stays_calm(player_module, tmp_path):
    messages: list[str] = []
    view = player_module.MediaPlayerView(str(make_junk(tmp_path / "broken.mp4")), video=True)
    view.failed.connect(messages.append)
    view.resize(560, 380); view.show()
    try:
        assert wait_until(lambda: bool(view.error_text), timeout=8.0)
        assert "can't be played" in view.error_text
        assert not view.play_btn.isEnabled() and not view.slider.isEnabled()
        view.toggle(); view.seek_by(1000)               # harmless once it has failed
        view.grab()                                      # the message paints without raising
    finally:
        view.shutdown()


def test_shutdown_can_be_repeated_and_stops_playback(player_module, tmp_path):
    view = player_module.MediaPlayerView(str(make_wav(tmp_path / "tone.wav")), video=False)
    view.show()
    assert wait_until(view.is_playing)
    view.shutdown()
    view.shutdown()
    assert not view.is_playing()
    view.close()


def test_the_video_surface_paints_a_frame_letterboxed(player_module):
    from PySide6.QtGui import QColor, QImage
    surface = player_module._VideoSurface(True)
    surface.resize(500, 300); surface.show()
    assert not surface.has_frame()
    frame = QImage(1920, 1080, QImage.Format.Format_RGB32)
    frame.fill(QColor("#336699"))
    surface.set_frame(frame)
    assert surface.has_frame()
    shot = surface.grab().toImage()
    assert shot.pixelColor(250, 150).name() == "#336699"            # the picture, in the middle
    assert shot.pixelColor(250, 2).name() == theme.BG               # a 16:9 frame leaves bars above and below


# ---------------------------------------------------------------- the Quick Look window around it
@pytest.fixture
def panel(player_module):
    from pcassistant.ui.preview_panel import PreviewPanel
    p = PreviewPanel()
    p.animate = False
    yield p
    p.hide(); p.close()


def show(p):
    from PySide6.QtCore import QRect
    p.show_overlay(QRect(300, 300, 640, 80), False)


def test_a_video_opens_as_a_player_in_a_larger_window(panel, tmp_path):
    clip = make_junk(tmp_path / "clip.mp4")
    assert panel.fill(file_result(clip))
    show(panel)
    assert panel.kind == "video"
    assert panel._media_view() is not None
    assert (panel.width(), panel.height()) == (1080, 760)
    assert not panel.zoom_in.isVisibleTo(panel)                      # zoom makes no sense for a clip
    assert "Ctrl+Space" in panel.scroll_hint.text()


def test_audio_gets_a_compact_player_and_its_length_in_the_header(panel, tmp_path):
    song = make_wav(tmp_path / "song.wav")
    assert panel.fill(file_result(song))
    show(panel)
    assert panel.kind == "audio"
    assert (panel.width(), panel.height()) == (600, 380)
    assert wait_until(lambda: "Length 0:0" in panel.meta.text())         # a 2 s clip: 0:01 or 0:02
    assert panel.meta.text().count("Length") == 1


def test_the_window_returns_to_its_normal_size_for_other_files(panel, tmp_path):
    from PySide6.QtCore import Qt
    from pcassistant.ui.preview_panel import PreviewPanel
    assert panel.fill(file_result(make_junk(tmp_path / "clip.mp4")))
    note = tmp_path / "notes.txt"
    note.write_text("hello there", encoding="utf-8")
    assert panel.fill(file_result(note))
    assert panel.kind == "text"
    assert (panel.width(), panel.height()) == (PreviewPanel.WIDTH, PreviewPanel.HEIGHT)
    assert panel._media_view() is None
    assert not panel.handle_media_key(Qt.Key.Key_Space, True)        # no clip open: the keys are not ours


def test_ctrl_space_plays_and_pauses_and_ctrl_arrows_seek(panel, tmp_path):
    from PySide6.QtCore import Qt
    assert panel.fill(file_result(make_wav(tmp_path / "song.wav", seconds=8.0)))
    show(panel)
    view = panel._media_view()
    assert wait_until(lambda: view.is_playing() and view._duration > 0)

    assert panel.handle_media_key(Qt.Key.Key_Space, True)
    assert wait_until(lambda: not view.is_playing())
    assert panel.handle_media_key(Qt.Key.Key_Space, True)
    assert wait_until(view.is_playing)

    assert panel.handle_media_key(Qt.Key.Key_Space, True)             # pause, then seek forward 5 s
    assert wait_until(lambda: not view.is_playing())
    before = view.player.position()
    assert panel.handle_media_key(Qt.Key.Key_Right, True)
    assert wait_until(lambda: view.player.position() >= before + 4500)
    assert panel.handle_media_key(Qt.Key.Key_Left, True)
    assert wait_until(lambda: view.player.position() <= before + 500)

    assert not panel.handle_media_key(Qt.Key.Key_Space, False)        # plain keys are not the player's
    assert not panel.handle_media_key(Qt.Key.Key_A, True)


def test_hiding_the_preview_stops_the_sound(panel, tmp_path):
    assert panel.fill(file_result(make_wav(tmp_path / "song.wav", seconds=8.0)))
    show(panel)
    view = panel._media_view()
    assert wait_until(view.is_playing)
    panel.hide()
    assert view._closed
    assert not view.is_playing()


def test_selecting_the_same_clip_again_does_not_restart_it(panel, tmp_path):
    song = make_wav(tmp_path / "song.wav", seconds=8.0)
    result = file_result(song)
    assert panel.fill(result)
    show(panel)
    view = panel._media_view()
    assert wait_until(view.is_playing)
    assert panel.fill(result)                                         # the list re-selects the same row
    assert panel._media_view() is view and view.is_playing()


def test_dragging_the_title_band_moves_the_window_with_the_cursor(panel, tmp_path):
    from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
    from PySide6.QtGui import QMouseEvent
    assert panel.fill(file_result(make_junk(tmp_path / "clip.mp4")))
    show(panel)
    left = Qt.MouseButton.LeftButton
    start = QPoint(panel.x(), panel.y())
    grab = QPointF(60, 12)                                            # inside the title band, not on a button
    panel.mousePressEvent(QMouseEvent(QEvent.Type.MouseButtonPress, grab, QPointF(start) + grab, left, left,
                                      Qt.KeyboardModifier.NoModifier))
    for step in range(1, 5):
        cursor = QPointF(start) + grab + QPointF(12 * step, 5 * step)
        panel.mouseMoveEvent(QMouseEvent(QEvent.Type.MouseMove, grab, cursor, Qt.MouseButton.NoButton, left,
                                         Qt.KeyboardModifier.NoModifier))
        assert (panel.x(), panel.y()) == (start.x() + 12 * step, start.y() + 5 * step)   # 1:1, no drifting
    panel.mouseReleaseEvent(QMouseEvent(QEvent.Type.MouseButtonRelease, grab, QPointF(panel.pos()) + grab, left,
                                        Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier))
    assert panel._mv_press is None


# ---------------------------------------------------------------- Ctrl+Q in the launcher
@pytest.fixture
def launcher(player_module, tmp_path):
    from pcassistant.bootstrap import build_services
    from pcassistant.plugins.app_index import AppEntry
    from pcassistant.ui.main_window import LauncherWindow
    from tests.helpers import FakeBackend
    apps = [AppEntry("Claude", r"C:\Apps\Claude.lnk", "Application", {"Path": r"C:\Apps\Claude.lnk"})]
    svc = build_services(directory=tmp_path, backend=FakeBackend(), scanners=[lambda: apps])
    svc.index.refresh()
    roots = {n: str(tmp_path) for n in ("Home", "Desktop", "Downloads", "Documents", "Pictures", "Music", "Videos")}
    w = LauncherWindow(svc, roots, auto_hide=False, sync=True)
    w.show()
    yield w, svc
    w.preview.hide(); w.preview.close(); w.details.close(); w.close()


def select_in_files(w, folder, name):
    w._set_mode(Mode.FILES, refresh=False)
    w._browse(str(folder))
    index = next(i for i, row in enumerate(w.model.rows) if row.result and row.result.title == name)
    w.list.setCurrentIndex(w.model.index(index))


def test_the_default_preview_setting_uses_the_built_in_window(launcher):
    w, svc = launcher
    for value, expected in (("auto", False), ("webengine", False), ("quicklook", True)):
        svc.settings.update(replace(svc.settings.value, preview_backend=value))
        assert w._use_quicklook() is expected


def test_ctrl_q_on_a_video_opens_the_player_even_if_quicklook_is_installed(launcher, tmp_path, monkeypatch):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from pcassistant.core import quicklook
    w, svc = launcher
    svc.settings.update(replace(svc.settings.value, preview_backend="auto"))
    talked: list[str] = []
    monkeypatch.setattr(quicklook, "running", lambda: True)
    monkeypatch.setattr(quicklook, "send", lambda *a, **k: talked.append("send") or True)
    make_junk(tmp_path / "holiday.mp4")
    select_in_files(w, tmp_path, "holiday.mp4")

    QTest.keyClick(w.edit, Qt.Key.Key_Q, Qt.KeyboardModifier.ControlModifier)
    assert w.preview.isVisible() and w.preview.kind == "video"
    assert w.preview._media_view() is not None
    assert talked == []                                              # the separate app is never involved

    QTest.keyClick(w.edit, Qt.Key.Key_Escape)
    assert not w.preview.isVisible()


def test_ctrl_space_in_the_launcher_controls_the_open_clip(launcher, tmp_path):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    w, _svc = launcher
    make_wav(tmp_path / "song.wav", seconds=8.0)
    select_in_files(w, tmp_path, "song.wav")
    QTest.keyClick(w.edit, Qt.Key.Key_Q, Qt.KeyboardModifier.ControlModifier)
    view = w.preview._media_view()
    assert w.preview.isVisible() and w.preview.kind == "audio" and view is not None
    assert wait_until(view.is_playing)

    QTest.keyClick(w.edit, Qt.Key.Key_Space, Qt.KeyboardModifier.ControlModifier)
    assert wait_until(lambda: not view.is_playing())
    assert w.preview.isVisible()                                     # Ctrl+Space pauses; it does not close
    QTest.keyClick(w.edit, Qt.Key.Key_Space, Qt.KeyboardModifier.ControlModifier)
    assert wait_until(view.is_playing)
