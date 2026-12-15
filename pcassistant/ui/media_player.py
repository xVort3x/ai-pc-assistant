"""A small media player for the Quick Look window: video or audio, with play/pause, a seek bar, the time
and the volume.

It plays through Qt Multimedia (the FFmpeg backend: MP4, MKV, WebM, MOV, AVI, MP3, FLAC, WAV, ...).
Video frames are painted by a plain widget instead of a native video window, so the player works inside
the translucent, frameless preview window without black boxes or flicker.  Nothing here needs WebEngine,
a codec pack or another app.
"""
from __future__ import annotations

import logging
import time

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QUrl, Signal
from PySide6.QtGui import QColor, QIcon, QImage, QPainter, QPainterPath, QPen, QPixmap, QPolygonF
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QSlider, QStyle, QVBoxLayout, QWidget

from . import icons, theme

try:                                                    # a trimmed-down Qt install may not ship it
    from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer, QVideoSink
    _MULTIMEDIA = True
except Exception:                                       # pragma: no cover - depends on the install
    _MULTIMEDIA = False

log = logging.getLogger(__name__)

NO_PLAY_TEXT = "This file can't be played here.\nPress Enter to open it in your player."
SEEK_STEP_MS = 5000
_MAX_FPS_GAP = 0.030                                    # paint at most ~33 frames a second
_state = {"volume": 0.8, "muted": False}                # kept between files, so browsing does not reset it


def multimedia_available() -> bool:
    return _MULTIMEDIA


def format_time(ms: int) -> str:
    """1:05 or 1:02:03 for a position or length in milliseconds."""
    seconds = max(0, int(ms)) // 1000
    hours, rest = divmod(seconds, 3600)
    minutes, secs = divmod(rest, 60)
    return f"{hours}:{minutes:02d}:{secs:02d}" if hours else f"{minutes}:{secs:02d}"


def _icon(kind: str, color: str, size: int = 18) -> QIcon:
    """A tiny drawn icon: play, pause, speaker or muted speaker."""
    scale = 2
    pm = QPixmap(size * scale, size * scale)
    pm.setDevicePixelRatio(scale)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    c = QColor(color)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(c)
    s = float(size)
    if kind == "play":
        p.drawPolygon(QPolygonF([QPointF(s * .30, s * .18), QPointF(s * .30, s * .82), QPointF(s * .82, s * .50)]))
    elif kind == "pause":
        p.drawRoundedRect(QRectF(s * .24, s * .18, s * .17, s * .64), 1.5, 1.5)
        p.drawRoundedRect(QRectF(s * .59, s * .18, s * .17, s * .64), 1.5, 1.5)
    else:                                               # speaker, with waves or a cross
        p.drawPolygon(QPolygonF([QPointF(s * .14, s * .40), QPointF(s * .32, s * .40), QPointF(s * .52, s * .22),
                                 QPointF(s * .52, s * .78), QPointF(s * .32, s * .60), QPointF(s * .14, s * .60)]))
        pen = QPen(c, 1.6)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        if kind == "muted":
            p.drawLine(QPointF(s * .64, s * .38), QPointF(s * .86, s * .62))
            p.drawLine(QPointF(s * .86, s * .38), QPointF(s * .64, s * .62))
        else:
            p.drawArc(QRectF(s * .46, s * .32, s * .26, s * .36), -60 * 16, 120 * 16)
            p.drawArc(QRectF(s * .42, s * .20, s * .44, s * .60), -60 * 16, 120 * 16)
    p.end()
    return QIcon(pm)


class _VideoSurface(QWidget):
    """Paints the current video frame, letterboxed on dark; shows a glyph (and a message) when there is none."""

    def __init__(self, video: bool):
        super().__init__()
        self._video = video
        self._frame: QImage | None = None
        self._message = ""
        self.setMinimumHeight(110)

    def set_message(self, text: str) -> None:
        self._message = text
        self._frame = None
        self.update()

    def has_frame(self) -> bool:
        return self._frame is not None and not self._frame.isNull()

    def set_frame(self, image: QImage) -> None:
        dpr = self.devicePixelRatioF()
        box = QSize(int(self.width() * dpr), int(self.height() * dpr))
        if box.isEmpty() or image.isNull():
            return
        # Scale once here, not on every paint, so a 4K frame costs the same as a small one to draw.
        scaled = image.scaled(box, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
        scaled.setDevicePixelRatio(dpr)
        self._frame = scaled
        self._message = ""
        self.update()

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(self.rect())
        clip = QPainterPath()
        clip.addRoundedRect(rect, 12, 12)
        p.setClipPath(clip)
        p.fillRect(rect, QColor(theme.BG))
        if self.has_frame():
            dpr = self._frame.devicePixelRatio() or 1.0
            w, h = self._frame.width() / dpr, self._frame.height() / dpr
            p.drawImage(QRectF((rect.width() - w) / 2, (rect.height() - h) / 2, w, h), self._frame)
        else:
            glyph = icons.glyph("video" if self._video else "music", 52, theme.MUTED)
            top = rect.height() / 2 - (44 if self._message else 26)
            p.drawPixmap(int((rect.width() - 52) / 2), int(top), glyph)
            if self._message:
                p.setPen(QColor(theme.MUTED))
                p.drawText(QRectF(12, top + 62, rect.width() - 24, 48),
                           Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop | Qt.TextFlag.TextWordWrap,
                           self._message)
        p.end()


class _SeekSlider(QSlider):
    """A slider that jumps to where you click instead of paging towards it."""

    def mousePressEvent(self, e) -> None:
        if e.button() == Qt.MouseButton.LeftButton and self.maximum() > 0 and self.width() > 0:
            value = QStyle.sliderValueFromPosition(self.minimum(), self.maximum(), int(e.position().x()), self.width())
            self.setValue(value)
            self.sliderMoved.emit(value)
        super().mousePressEvent(e)


class MediaPlayerView(QWidget):
    """Plays one audio or video file; starts at once, like Quick Look."""

    duration_known = Signal(int)                        # milliseconds, once the length is known
    failed = Signal(str)

    def __init__(self, path: str, video: bool = True, autoplay: bool = True, parent: QWidget | None = None):
        super().__init__(parent)
        self.path, self.video = path, video
        self._seeking = False
        self._ended = False
        self._duration = 0
        self._last_frame = 0.0
        self._closed = False
        self.error_text = ""

        self.surface = _VideoSurface(video)
        self.play_btn = self._button("play", "Play / pause  (Ctrl+Space)")
        self.slider = _SeekSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(0, 0)
        self.slider.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.slider.setStyleSheet(
            "QSlider{min-height:18px;}"
            "QSlider::groove:horizontal{height:4px;background:rgba(255,255,255,0.18);border-radius:2px;}"
            f"QSlider::sub-page:horizontal{{background:{theme.ACCENT};border-radius:2px;}}"
            "QSlider::handle:horizontal{background:#f2f2f2;width:12px;height:12px;margin:-4px 0;border-radius:6px;}")
        self.time_label = QLabel("0:00 / 0:00")
        self.time_label.setObjectName("muted")
        self.time_label.setMinimumWidth(84)
        self.time_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.mute_btn = self._button("speaker", "Mute")
        self.volume = QSlider(Qt.Orientation.Horizontal)
        self.volume.setRange(0, 100)
        self.volume.setValue(int(round(_state["volume"] * 100)))
        self.volume.setFixedWidth(62)
        self.volume.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.volume.setStyleSheet(self.slider.styleSheet())

        bar = QHBoxLayout()
        bar.setContentsMargins(2, 0, 2, 0)
        bar.setSpacing(8)
        for widget in (self.play_btn, self.slider, self.time_label, self.mute_btn, self.volume):
            bar.addWidget(widget, 1 if widget is self.slider else 0)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        lay.addWidget(self.surface, 1)
        lay.addLayout(bar)

        self.player = None
        self.audio = None
        self.sink = None
        if not _MULTIMEDIA:
            self._fail("Video and audio playback isn't available in this install.\nPress Enter to open the file.")
            return
        self.player = QMediaPlayer(self)
        self.audio = QAudioOutput(self)
        self.audio.setVolume(_state["volume"])
        self.audio.setMuted(_state["muted"])
        self.player.setAudioOutput(self.audio)
        if video:
            self.sink = QVideoSink(self)
            self.player.setVideoSink(self.sink)
            self.sink.videoFrameChanged.connect(self._on_frame)
        self.player.positionChanged.connect(self._on_position)
        self.player.durationChanged.connect(self._on_duration)
        self.player.playbackStateChanged.connect(self._on_state)
        self.player.mediaStatusChanged.connect(self._on_status)
        self.player.errorOccurred.connect(self._on_error)
        self.play_btn.clicked.connect(self.toggle)
        self.mute_btn.clicked.connect(self.toggle_mute)
        self.volume.valueChanged.connect(self._set_volume)
        self.slider.sliderPressed.connect(self._seek_start)
        self.slider.sliderReleased.connect(self._seek_end)
        self.slider.sliderMoved.connect(self._seek_to)
        self._sync_mute_icon()
        self.player.setSource(QUrl.fromLocalFile(path))
        if autoplay:
            self.player.play()

    # ------------------------------------------------------------------ building
    @staticmethod
    def _button(kind: str, tip: str) -> QPushButton:
        b = QPushButton()
        b.setObjectName("iconbtn")
        b.setIcon(_icon(kind, theme.TEXT))
        b.setIconSize(QSize(18, 18))
        b.setFixedSize(30, 28)
        b.setToolTip(tip)
        b.setCursor(Qt.CursorShape.PointingHandCursor)
        b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        return b

    # ------------------------------------------------------------------ controls
    def is_playing(self) -> bool:
        return self.player is not None and self.player.playbackState() == QMediaPlayer.PlaybackState.PlayingState

    def toggle(self) -> None:
        if self.player is None or self.error_text:
            return
        if self.is_playing():
            self.player.pause()
        else:
            self.player.play()

    def seek_by(self, delta_ms: int) -> None:
        if self.player is None or self.error_text:
            return
        top = self._duration or self.player.duration()
        self.player.setPosition(max(0, min(top, self.player.position() + int(delta_ms))))

    def toggle_mute(self) -> None:
        if self.audio is None:
            return
        self.audio.setMuted(not self.audio.isMuted())
        _state["muted"] = self.audio.isMuted()
        self._sync_mute_icon()

    def _set_volume(self, value: int) -> None:
        _state["volume"] = value / 100.0
        if self.audio is not None:
            self.audio.setVolume(_state["volume"])
            if value > 0 and self.audio.isMuted():
                self.audio.setMuted(False)
                _state["muted"] = False
        self._sync_mute_icon()

    def _sync_mute_icon(self) -> None:
        muted = bool(self.audio.isMuted()) if self.audio is not None else _state["muted"]
        self.mute_btn.setIcon(_icon("muted" if muted else "speaker", theme.TEXT))
        self.mute_btn.setToolTip("Unmute" if muted else "Mute")

    def _seek_start(self) -> None:
        self._seeking = True

    def _seek_end(self) -> None:
        self._seeking = False
        if self.player is not None:
            self.player.setPosition(self.slider.value())

    def _seek_to(self, value: int) -> None:
        if self.player is not None:
            self.player.setPosition(int(value))
            self._show_time(int(value))

    # ------------------------------------------------------------------ player events
    def _on_frame(self, frame) -> None:
        if self._closed or not frame.isValid():
            return
        now = time.monotonic()
        if now - self._last_frame < _MAX_FPS_GAP:
            return                                       # keep up rather than queue frames
        self._last_frame = now
        image = frame.toImage()
        if not image.isNull():
            self.surface.set_frame(image)

    def _on_position(self, ms: int) -> None:
        if not self._seeking:
            self.slider.blockSignals(True)
            self.slider.setValue(int(ms))
            self.slider.blockSignals(False)
        self._show_time(int(ms))

    def _on_duration(self, ms: int) -> None:
        self._duration = int(ms)
        self.slider.setRange(0, max(0, int(ms)))
        self._show_time(self.player.position() if self.player is not None else 0)
        if ms > 0:
            self.duration_known.emit(int(ms))

    def _show_time(self, position: int) -> None:
        self.time_label.setText(f"{format_time(position)} / {format_time(self._duration)}")

    def _on_state(self, state) -> None:
        playing = state == QMediaPlayer.PlaybackState.PlayingState
        self.play_btn.setIcon(_icon("pause" if playing else "play", theme.TEXT))

    def _on_status(self, status) -> None:
        self._ended = status == QMediaPlayer.MediaStatus.EndOfMedia
        if status == QMediaPlayer.MediaStatus.InvalidMedia:
            self._fail(NO_PLAY_TEXT)

    def _on_error(self, _error, text: str = "") -> None:
        log.info("could not play %s: %s", self.path, text)
        self._fail(NO_PLAY_TEXT)

    def _fail(self, text: str) -> None:
        if self.error_text:
            return
        self.error_text = text
        self.surface.set_message(text)
        for widget in (self.play_btn, self.slider, self.mute_btn, self.volume):
            widget.setEnabled(False)
        self.failed.emit(text)

    # ------------------------------------------------------------------ lifetime
    def shutdown(self) -> None:
        """Stop playing and let go of the file (and the sound) right away."""
        if self._closed:
            return
        self._closed = True
        if self.sink is not None:
            try:
                self.sink.videoFrameChanged.disconnect(self._on_frame)
            except (RuntimeError, TypeError):
                pass
        if self.player is not None:
            try:
                self.player.stop()
                self.player.setSource(QUrl())
            except RuntimeError:
                pass

    def closeEvent(self, e) -> None:
        self.shutdown()
        super().closeEvent(e)
