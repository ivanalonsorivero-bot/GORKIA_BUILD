#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
ROOT_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"

# Si el usuario colocó GorkIA.app compilado aquí dentro, abrirlo directamente
if [ -d "$SCRIPT_DIR/GorkIA.app" ]; then
    open "$SCRIPT_DIR/GorkIA.app"
    exit 0
fi

cd "$ROOT_DIR"
exec ./Iniciar_GorkIA.command

