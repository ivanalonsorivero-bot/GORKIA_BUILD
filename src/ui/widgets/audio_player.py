"""Reproductor nativo de audio MP3 con PySide6.QtMultimedia (Play / Pausa / Stop)."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, QUrl
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QSlider

try:
    from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer

    HAS_MULTIMEDIA = True
except Exception:  # noqa: BLE001
    QAudioOutput = None  # type: ignore[assignment]
    QMediaPlayer = None  # type: ignore[assignment]
    HAS_MULTIMEDIA = False


def _fmt_ms(ms: int) -> str:
    secs = max(0, int(ms // 1000))
    return f"{secs // 60:02d}:{secs % 60:02d}"


class AudioPlayerBar(QFrame):
    """Barra compacta de reproducción nativa para audios TTS MP3."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setProperty("card", True)
        self._current_path: Path | None = None
        self._duration_ms: int = 0
        self._player = None
        self._audio_output = None
        self._backend_initialized = False

        self._build_ui()

    def _build_ui(self) -> None:
        layout = QHBoxLayout(self)
        layout.setContentsMargins(8, 6, 8, 6)
        layout.setSpacing(8)

        self.btn_play = QPushButton("Play")
        self.btn_play.setProperty("variant", "accent")
        self.btn_play.setFixedWidth(68)
        self.btn_play.clicked.connect(self.play)

        self.btn_pause = QPushButton("Pausa")
        self.btn_pause.setFixedWidth(68)
        self.btn_pause.clicked.connect(self.pause)

        self.btn_stop = QPushButton("Stop")
        self.btn_stop.setFixedWidth(62)
        self.btn_stop.clicked.connect(self.stop)

        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(0, 0)
        self.slider.sliderMoved.connect(self._on_seek)

        self.time_label = QLabel("00:00 / 00:00")
        self.time_label.setProperty("role", "subtitle")

        self.status_label = QLabel("Audio listo")
        self.status_label.setProperty("role", "subtitle")

        layout.addWidget(self.btn_play)
        layout.addWidget(self.btn_pause)
        layout.addWidget(self.btn_stop)
        layout.addWidget(self.slider, 1)
        layout.addWidget(self.time_label)
        layout.addWidget(self.status_label)

        self._set_controls_enabled(False)

    def _ensure_media_backend(self) -> None:
        if self._backend_initialized:
            return
        self._backend_initialized = True
        if not HAS_MULTIMEDIA:
            self.status_label.setText("QtMultimedia no disponible")
            return
        try:
            self._audio_output = QAudioOutput(self)
            self._audio_output.setVolume(0.9)
            self._player = QMediaPlayer(self)
            self._player.setAudioOutput(self._audio_output)
            self._player.positionChanged.connect(self._on_position_changed)
            self._player.durationChanged.connect(self._on_duration_changed)
            self._player.playbackStateChanged.connect(self._on_state_changed)
            self._player.errorOccurred.connect(self._on_error)
        except Exception:  # noqa: BLE001
            self._player = None
            self._audio_output = None
            self.status_label.setText("Sin dispositivo de audio")

    def _set_controls_enabled(self, enabled: bool) -> None:
        self.btn_play.setEnabled(enabled)
        self.btn_pause.setEnabled(enabled)
        self.btn_stop.setEnabled(enabled)
        self.slider.setEnabled(enabled)

    def load_file(self, file_path: Path, *, auto_play: bool = True, label: str = "") -> None:
        self._current_path = file_path
        if not file_path.exists():
            self.status_label.setText("Archivo de audio no encontrado")
            self._set_controls_enabled(False)
            return

        self._ensure_media_backend()
        if not self._player:
            self.status_label.setText(f"MP3 guardado ({file_path.name})")
            self._set_controls_enabled(False)
            return

        self._player.stop()
        self._player.setSource(QUrl.fromLocalFile(str(file_path.resolve())))
        self._set_controls_enabled(True)
        self.status_label.setText(label or file_path.name)
        if auto_play:
            self._player.play()

    def clear(self) -> None:
        if self._player:
            self._player.stop()
            self._player.setSource(QUrl())
        self._current_path = None
        self._duration_ms = 0
        self.slider.setRange(0, 0)
        self.time_label.setText("00:00 / 00:00")
        self.status_label.setText("Sin audio")
        self._set_controls_enabled(False)

    def play(self) -> None:
        if self._player and self._current_path:
            self._player.play()

    def pause(self) -> None:
        if self._player:
            self._player.pause()

    def stop(self) -> None:
        if self._player:
            self._player.stop()

    def _on_seek(self, position_ms: int) -> None:
        if self._player:
            self._player.setPosition(position_ms)

    def _on_position_changed(self, pos_ms: int) -> None:
        if not self.slider.isSliderDown():
            self.slider.setValue(pos_ms)
        self.time_label.setText(f"{_fmt_ms(pos_ms)} / {_fmt_ms(self._duration_ms)}")

    def _on_duration_changed(self, dur_ms: int) -> None:
        self._duration_ms = max(0, dur_ms)
        self.slider.setRange(0, self._duration_ms)
        self.time_label.setText(f"00:00 / {_fmt_ms(self._duration_ms)}")

    def _on_state_changed(self, state) -> None:
        if not HAS_MULTIMEDIA or not QMediaPlayer:
            return
        if state == QMediaPlayer.PlaybackState.PlayingState:
            self.status_label.setText("Reproduciendo...")
        elif state == QMediaPlayer.PlaybackState.PausedState:
            self.status_label.setText("En pausa")
        else:
            if self._current_path:
                self.status_label.setText("Listo")

    def _on_error(self, _error, error_string: str) -> None:
        self.status_label.setText(f"Error audio: {error_string[:50]}")
