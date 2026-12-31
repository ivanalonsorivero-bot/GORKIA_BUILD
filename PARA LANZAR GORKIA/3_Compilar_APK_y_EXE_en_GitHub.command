#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
ROOT_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"

clear
echo "========================================================================"
echo "  ASISTENTE FACIL: FABRICAR GorkIA_Movil.apk (Android) y GorkIA.exe"
echo "========================================================================"
echo ""
echo "Tranquilo: tus datos privados (config.json y criterio_y_datos.db)"
echo "NO se tocan ni se suben jamas."
echo ""

python3 "$ROOT_DIR/scripts/prepare_android_bundle.py" >/dev/null
rm -rf "$ROOT_DIR/android_bolsillo/src/src"

STAGE_DIR="/tmp/gorkia_cloud_build"
rm -rf "$STAGE_DIR"
mkdir -p "$STAGE_DIR"

rsync -a \
    --exclude ".git" \
    --exclude ".DS_Store" \
    --exclude "__pycache__" \
    --exclude "*.pyc" \
    --exclude ".pytest_cache" \
    --exclude "config.json" \
    --exclude "config.json.tmp" \
    --exclude "criterio_y_datos*.db" \
    --exclude "criterio_y_datos*.db-journal" \
    --exclude "gorkia_en_uso*.json" \
    --exclude "gorkia.log" \
    --exclude "audio_cache/" \
    --exclude "exports/" \
    --exclude "inbox_contexto/" \
    --exclude "build/" \
    --exclude "dist/" \
    --exclude "android_bolsillo/build/" \
    --exclude "android_bolsillo/src/src/" \
    --exclude "*.exe" \
    --exclude "*.apk" \
    --exclude "*.app" \
    --exclude "*.zip" \
    --exclude "*.tar.gz" \
    --exclude "*.dmg" \
    "$ROOT_DIR/" "$STAGE_DIR/"

if [ -f "$STAGE_DIR/config.json" ] || compgen -G "$STAGE_DIR/*.db" > /dev/null; then
    echo "[ERROR DE SEGURIDAD] Se detecto un archivo privado en temporal. Abortando."
    exit 1
fi

SAVED_REPO_FILE="$HOME/.gorkia_github_repo_url"
DEFAULT_REPO=""
if [ -f "$SAVED_REPO_FILE" ]; then
    DEFAULT_REPO="$(cat "$SAVED_REPO_FILE" | xargs)"
fi

echo "------------------------------------------------------------------------"
echo "PREGUNTA 1 DE 2 — ENLACE DE TU REPOSITORIO DE GITHUB"
if [ -n "$DEFAULT_REPO" ]; then
    echo "(Pulsa ENTER directamente para usar: $DEFAULT_REPO)"
else
    echo "(Ejemplo: https://github.com/tuusuario/gorkia-build.git)"
fi
echo "------------------------------------------------------------------------"
read -r -p "Pega aqui el enlace y pulsa ENTER: " REPO_URL

REPO_URL="$(echo "$REPO_URL" | xargs)"
if [ -z "$REPO_URL" ] && [ -n "$DEFAULT_REPO" ]; then
    REPO_URL="$DEFAULT_REPO"
fi
if [ -z "$REPO_URL" ]; then
    echo "No pegaste ningun enlace. Cerrando."
    read -r -p "Pulsa ENTER para salir..." _
    exit 0
fi
if [[ "$REPO_URL" != https://github.com/* ]]; then
    echo "[AVISO] Eso no es un enlace https://github.com/... (¿pegaste el token sin querer en la Pregunta 1?)."
    read -r -p "Pulsa ENTER para salir y vuelve a abrirlo..." _
    exit 1
fi
echo "$REPO_URL" > "$SAVED_REPO_FILE"

# Asegurar que termina en .git limpio
REPO_CLEAN="${REPO_URL%/}"
ACTIONS_URL="${REPO_CLEAN%.git}/actions"
if [[ "$REPO_CLEAN" != *.git ]]; then
    REPO_CLEAN="${REPO_CLEAN}.git"
fi

# Extraer automaticamente el usuario de la URL https://github.com/USUARIO/REPO.git
GH_USER="$(echo "$REPO_CLEAN" | sed -E 's#^https://github\.com/([^/]+)/.*#\1#')"

echo ""
echo "------------------------------------------------------------------------"
echo "PREGUNTA 2 DE 2 — TU CODIGO TOKEN DE GITHUB (empieza por ghp_...)"
echo "Si aun no lo tienes copiado, abre este enlace en tu navegador:"
echo "https://github.com/settings/tokens/new?description=GorkIA-Build&scopes=repo,workflow"
echo "(Baja al final, pulsa el boton verde 'Generate token' y copialo)."
echo "------------------------------------------------------------------------"
read -r -p "Pega aqui el codigo ghp_... (si se vera en pantalla) y pulsa ENTER: " GH_TOKEN

GH_TOKEN="$(echo "$GH_TOKEN" | xargs)"
if [ -z "$GH_TOKEN" ]; then
    echo "No pegaste el token. Cerrando."
    read -r -p "Pulsa ENTER para salir..." _
    exit 0
fi

AUTH_URL="https://${GH_USER}:${GH_TOKEN}@${REPO_CLEAN#https://}"

cd "$STAGE_DIR"
git init -b main >/dev/null
git config user.name "GorkIA Builder"
git config user.email "builder@gorkia.local"
git add .
git commit -m "Compilar GorkIA Android APK + Windows EXE" >/dev/null

echo ""
echo "Enviando codigo a GitHub para empezar la compilacion..."
if git push --force "$AUTH_URL" main:main; then
    rm -rf "$STAGE_DIR"
    echo ""
    echo "========================================================================"
    echo "  ¡PERFECTO! YA SE ESTA FABRICANDO EN GITHUB."
    echo "  Se va a abrir tu navegador en:"
    echo "  $ACTIONS_URL"
    echo ""
    echo "  Solo espera unos 4-5 minutos a que salga el circulo VERDE,"
    echo "  entra en 'Compile GorkIA...' y abajo del todo descarga:"
    echo "    - GorkIA-Android-APK"
    echo "    - GorkIA-Windows-EXE"
    echo "========================================================================"
    open "$ACTIONS_URL" 2>/dev/null || true
else
    rm -rf "$STAGE_DIR"
    echo ""
    echo "[ERROR] GitHub rechazo el envio. Revisa que:"
    echo "  1) El enlace sea exactamente el de tu repositorio (https://github.com/usuario/nombre.git)"
    echo "  2) El token empiece por ghp_ y tenga marcadas las casillas 'repo' y 'workflow'."
fi

echo ""
read -r -p "Pulsa ENTER para cerrar esta ventana..." _
