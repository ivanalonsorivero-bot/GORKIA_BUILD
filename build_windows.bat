@echo off
setlocal enabledelayedexpansion

echo ========================================================
echo   Compilando GorkIA (Windows x64 portable .exe)
echo ========================================================

python --version || (
    echo [ERROR] Python 3.11+ no encontrado en PATH.
    exit /b 1
)

python -m pip install --upgrade pip
python -m pip install -r requirements.txt pyinstaller

if exist build rmdir /s /q build
if exist dist rmdir /s /q dist

python -m PyInstaller ^
    --noconfirm ^
    --clean ^
    --onefile ^
    --windowed ^
    --name GorkIA ^
    --add-data "src\database\schema.sql;src\database" ^
    --collect-data certifi ^
    --hidden-import PySide6.QtMultimedia ^
    --hidden-import youtube_transcript_api ^
    --hidden-import edge_tts ^
    --hidden-import markdown.extensions.tables ^
    --hidden-import markdown.extensions.fenced_code ^
    --hidden-import markdown.extensions.sane_lists ^
    --hidden-import markdown.extensions.nl2br ^
    --hidden-import sqlite3 ^
    --exclude-module PySide6.QtWebEngineCore ^
    --exclude-module PySide6.QtWebEngineWidgets ^
    --exclude-module PySide6.QtWebEngineQuick ^
    --exclude-module PySide6.Qt3DCore ^
    --exclude-module PySide6.Qt3DRender ^
    --exclude-module PySide6.Qt3DInput ^
    --exclude-module PySide6.Qt3DLogic ^
    --exclude-module PySide6.Qt3DExtras ^
    --exclude-module PySide6.QtQml ^
    --exclude-module PySide6.QtQuick ^
    --exclude-module PySide6.QtQuickWidgets ^
    --exclude-module PySide6.QtCharts ^
    --exclude-module PySide6.QtDataVisualization ^
    --exclude-module PySide6.QtPdf ^
    --exclude-module PySide6.QtPdfWidgets ^
    --exclude-module PySide6.QtDesigner ^
    --exclude-module PySide6.QtSql ^
    --exclude-module PySide6.QtBluetooth ^
    --exclude-module PySide6.QtNfc ^
    --exclude-module PySide6.QtPositioning ^
    --exclude-module PySide6.QtSensors ^
    --exclude-module PySide6.QtSerialPort ^
    --exclude-module PySide6.QtWebSockets ^
    --exclude-module tkinter ^
    --exclude-module torch ^
    --exclude-module tensorflow ^
    --exclude-module numpy ^
    --exclude-module pandas ^
    --exclude-module scipy ^
    main.py

if errorlevel 1 (
    echo [ERROR] Fallo en la compilacion con PyInstaller.
    exit /b 1
)

echo.
echo [OK] Ejecutable portable generado en: dist\GorkIA.exe
echo Copia GorkIA.exe a tu carpeta o pendrive exFAT; creara criterio_y_datos.db y config.json a su lado.
endlocal

