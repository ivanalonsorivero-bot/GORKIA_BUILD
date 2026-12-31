"""Hilos secundarios (QThread) para todas las llamadas de red (IA/TTS/YouTube) e ingesta pesada."""

from __future__ import annotations

import traceback
from collections.abc import Callable
from typing import Any

from PySide6.QtCore import QThread, Signal

CLEAN_ERROR_TYPES = (
    "LLMError",
    "TTSError",
    "FinanceError",
    "YouTubeTranscriptError",
    "ValueError",
    "RuntimeError",
)


class TaskWorker(QThread):
    """Ejecuta una función Python en un hilo secundario sin bloquear la interfaz Qt."""

    progress = Signal(str)
    succeeded = Signal(object)
    failed = Signal(str)

    def __init__(self, fn: Callable[..., Any], *args: Any, pass_progress: bool = False, **kwargs: Any) -> None:
        super().__init__()
        self._fn = fn
        self._args = args
        self._kwargs = kwargs
        self._pass_progress = pass_progress

    def run(self) -> None:
        try:
            if self._pass_progress:
                result = self._fn(*self._args, progress_cb=self.progress.emit, **self._kwargs)
            else:
                result = self._fn(*self._args, **self._kwargs)
            self.succeeded.emit(result)
        except Exception as exc:  # noqa: BLE001
            msg = str(exc).strip() or exc.__class__.__name__
            if exc.__class__.__name__ not in CLEAN_ERROR_TYPES:
                msg = f"{msg}\n\n{traceback.format_exc(limit=4)}"
            self.failed.emit(msg)
