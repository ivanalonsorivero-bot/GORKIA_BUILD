"""Registro ligero en tiempo real (gorkia.log en carpeta portable + salida en Terminal).

Nunca registra API keys ni secretos.
"""

from __future__ import annotations

from datetime import datetime
from src.paths import get_base_dir


def log_event(message: str) -> None:
    ts = datetime.now().strftime("%H:%M:%S")
    line = f"[{ts}] {message}"
    print(line, flush=True)
    try:
        log_path = get_base_dir() / "gorkia.log"
        with log_path.open("a", encoding="utf-8") as fh:
            fh.write(line + "\n")
    except OSError:
        pass

