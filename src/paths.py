"""Gestión de rutas 100% portables para Windows (.exe), macOS (.app) y código fuente.

Regla fundamental:
- Los datos del usuario (criterio_y_datos.db, config.json, inbox_contexto/,
  audio_cache/, exports/) SIEMPRE viven junto al ejecutable (o raíz del proyecto
  en desarrollo), nunca en AppData, ~/ ni en la carpeta temporal _MEIPASS.
- Los recursos estáticos empaquetados (como schema.sql) se leen desde _MEIPASS
  cuando la app corre congelada con PyInstaller.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path


LAUNCHER_SUBFOLDER_NAME = "PARA LANZAR GORKIA"


def resolve_frozen_base_dir(executable_path: Path) -> Path:
    """Calcula la carpeta raíz portable a partir de sys.executable en modo frozen.

    Casos soportados:
    - Windows onefile/onedir: E:\\GorkIA\\GorkIA.exe -> E:\\GorkIA
    - Subcarpeta ordenada: E:\\GorkIA\\PARA LANZAR GORKIA\\GorkIA.exe -> E:\\GorkIA
    - macOS .app bundle: /Volumes/USB/GorkIA.app/Contents/MacOS/GorkIA -> /Volumes/USB
    - macOS .app en subcarpeta: .../GORKIA/PARA LANZAR GORKIA/GorkIA.app/... -> .../GORKIA
    """
    resolved = executable_path.resolve()

    base_dir = resolved.parent
    for parent in resolved.parents:
        if parent.suffix.lower() == ".app":
            base_dir = parent.parent
            break

    # Si el ejecutable vive dentro de la subcarpeta "PARA LANZAR GORKIA", subir a la raíz del proyecto
    # (salvo que alguien haya copiado únicamente esa subcarpeta con su propio criterio_y_datos.db dentro)
    if base_dir.name.strip().upper() == LAUNCHER_SUBFOLDER_NAME:
        if not (base_dir / "criterio_y_datos.db").exists():
            return base_dir.parent

    return base_dir


def get_base_dir() -> Path:
    """Devuelve la carpeta raíz portable donde residen todos los datos del usuario."""
    override = os.environ.get("GORKIA_BASE_DIR", "").strip()
    if override:
        base = Path(override).expanduser().resolve()
        base.mkdir(parents=True, exist_ok=True)
        return base

    if getattr(sys, "frozen", False):
        return resolve_frozen_base_dir(Path(sys.executable))

    # Modo desarrollo: raíz del repositorio (padre de src/)
    return Path(__file__).resolve().parent.parent


def get_resource_path(relative_path: str | Path) -> Path:
    """Devuelve la ruta a un recurso de solo lectura (ej. src/database/schema.sql)."""
    rel = Path(relative_path)
    meipass = getattr(sys, "_MEIPASS", None)
    if getattr(sys, "frozen", False) and meipass:
        candidate = Path(meipass) / rel
        if candidate.exists():
            return candidate
    return Path(__file__).resolve().parent.parent / rel


def get_db_path() -> Path:
    return get_base_dir() / "criterio_y_datos.db"


def get_config_path() -> Path:
    return get_base_dir() / "config.json"


def get_inbox_dir(create: bool = False) -> Path:
    path = get_base_dir() / "inbox_contexto"
    if create:
        path.mkdir(parents=True, exist_ok=True)
    return path


def get_audio_cache_dir(create: bool = False) -> Path:
    path = get_base_dir() / "audio_cache"
    if create:
        path.mkdir(parents=True, exist_ok=True)
    return path


def get_exports_dir(create: bool = False) -> Path:
    path = get_base_dir() / "exports"
    if create:
        path.mkdir(parents=True, exist_ok=True)
    return path

