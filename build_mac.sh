#!/usr/bin/env bash
set -euo pipefail

echo "========================================================"
echo "  Compilando GorkIA (macOS portable .app)"
echo "========================================================"

PYTHON_BIN="${PYTHON_BIN:-python3}"
"$PYTHON_BIN" --version

"$PYTHON_BIN" -m pip install --upgrade pip
"$PYTHON_BIN" -m pip install -r requirements.txt pyinstaller

rm -rf build dist

"$PYTHON_BIN" -m PyInstaller \
    --noconfirm \
    --clean \
    --onedir \
    --windowed \
    --name GorkIA \
    --osx-bundle-identifier com.gorkia.app \
    --add-data "src/database/schema.sql:src/database" \
    --hidden-import PySide6.QtMultimedia \
    --hidden-import youtube_transcript_api \
    --hidden-import edge_tts \
    --hidden-import markdown.extensions.tables \
    --hidden-import markdown.extensions.fenced_code \
    --hidden-import markdown.extensions.sane_lists \
    --hidden-import markdown.extensions.nl2br \
    --hidden-import sqlite3 \
    --exclude-module PySide6.QtWebEngineCore \
    --exclude-module PySide6.QtWebEngineWidgets \
    --exclude-module PySide6.QtWebEngineQuick \
    --exclude-module PySide6.Qt3DCore \
    --exclude-module PySide6.Qt3DRender \
    --exclude-module PySide6.Qt3DInput \
    --exclude-module PySide6.Qt3DLogic \
    --exclude-module PySide6.Qt3DExtras \
    --exclude-module PySide6.QtQml \
    --exclude-module PySide6.QtQuick \
    --exclude-module PySide6.QtQuickWidgets \
    --exclude-module PySide6.QtCharts \
    --exclude-module PySide6.QtDataVisualization \
    --exclude-module PySide6.QtPdf \
    --exclude-module PySide6.QtPdfWidgets \
    --exclude-module PySide6.QtDesigner \
    --exclude-module PySide6.QtSql \
    --exclude-module PySide6.QtBluetooth \
    --exclude-module PySide6.QtNfc \
    --exclude-module PySide6.QtPositioning \
    --exclude-module PySide6.QtSensors \
    --exclude-module PySide6.QtSerialPort \
    --exclude-module PySide6.QtWebSockets \
    --exclude-module tkinter \
    --exclude-module torch \
    --exclude-module tensorflow \
    --exclude-module numpy \
    --exclude-module pandas \
    --exclude-module scipy \
    main.py

echo ""
echo "[OK] Paquete portable generado en: dist/GorkIA.app"
echo "Coloca GorkIA.app junto a GorkIA.exe en tu pendrive exFAT: ambos leeran criterio_y_datos.db y config.json de esa misma carpeta."

