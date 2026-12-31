#!/usr/bin/env bash
set -euo pipefail

# Cambia automáticamente a la carpeta donde reside este archivo
cd "$(dirname "$0")"

VENV_DIR="$HOME/gorkia-venv"

if [ ! -x "$VENV_DIR/bin/python" ]; then
    echo "Creando entorno virtual de GorkIA por primera vez..."
    python3.14 -m venv "$VENV_DIR"
    "$VENV_DIR/bin/pip" install -r requirements.txt
elif ! "$VENV_DIR/bin/python" -c "import edge_tts, youtube_transcript_api" >/dev/null 2>&1; then
    echo "Actualizando dependencias nuevas de GorkIA..."
    "$VENV_DIR/bin/pip" install -r requirements.txt
fi

exec "$VENV_DIR/bin/python" main.py

