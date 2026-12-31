"""Prepara el paquete Android (android_bolsillo/src/src) copiando solo el motor Python puro (sin PySide6/TTS)."""

from __future__ import annotations

from pathlib import Path
import shutil

REPO_ROOT = Path(__file__).resolve().parent.parent
SRC_ROOT = REPO_ROOT / "src"
ANDROID_ENGINE_DEST = REPO_ROOT / "android_bolsillo" / "src" / "src"

PURE_PYTHON_FILES = [
    "__init__.py",
    "config.py",
    "paths.py",
    "database/__init__.py",
    "database/schema.sql",
    "database/connection.py",
    "database/repositories.py",
    "core/__init__.py",
    "core/prompts.py",
    "core/retrieval.py",
    "core/evaluator.py",
    "core/exporter.py",
    "services/__init__.py",
    "services/llm_client.py",
    "services/finance_client.py",
    "services/tts_client.py",
]


def sync_schema_embedded() -> Path:
    """Sincroniza src/database/schema_embedded.py a partir de src/database/schema.sql."""
    schema_sql = (SRC_ROOT / "database" / "schema.sql").read_text(encoding="utf-8")
    embedded_path = SRC_ROOT / "database" / "schema_embedded.py"
    content = (
        '"""Respaldo embebido automático de schema.sql para ejecución dentro de APK Android."""\n\n'
        f"SCHEMA_SQL = {schema_sql!r}\n"
    )
    embedded_path.write_text(content, encoding="utf-8")
    return embedded_path


def prepare_android_bundle() -> Path:
    sync_schema_embedded()
    if ANDROID_ENGINE_DEST.exists():
        shutil.rmtree(ANDROID_ENGINE_DEST)

    files_to_copy = [*PURE_PYTHON_FILES, "database/schema_embedded.py"]
    for rel in files_to_copy:
        src_file = SRC_ROOT / rel
        dst_file = ANDROID_ENGINE_DEST / rel
        dst_file.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src_file, dst_file)

    return ANDROID_ENGINE_DEST


if __name__ == "__main__":
    dest = prepare_android_bundle()
    print(f"[OK] Motor puro copiado para Android APK en: {dest}")

