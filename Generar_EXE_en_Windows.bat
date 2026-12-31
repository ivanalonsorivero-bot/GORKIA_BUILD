@echo off
setlocal enabledelayedexpansion
chcp 65001 >nul

cd /d "%~dp0"

echo ====================================================================
echo   Generador automatico de GorkIA.exe (100%% portable para Windows)
echo   Compila en carpeta temporal para NO ensuciar Google Drive
echo ====================================================================
echo.

set "VENV_DIR=%USERPROFILE%\gorkia-venv"
if not exist "%VENV_DIR%\Scripts\python.exe" (
    echo Preparando entorno Python primero...
    call Iniciar_GorkIA_Windows.bat
)

if not exist "%VENV_DIR%\Scripts\python.exe" (
    echo [ERROR] No se encontro el entorno Python en "%VENV_DIR%".
    pause
    exit /b 1
)

"%VENV_DIR%\Scripts\pip.exe" install -r requirements.txt pyinstaller

set "BUILD_TMP=%TEMP%\gorkia_exe_build"
if exist "%BUILD_TMP%" rmdir /s /q "%BUILD_TMP%"
mkdir "%BUILD_TMP%"

"%VENV_DIR%\Scripts\python.exe" -m PyInstaller ^
    --noconfirm ^
    --clean ^
    --onefile ^
    --windowed ^
    --name GorkIA ^
    --workpath "%BUILD_TMP%\build" ^
    --distpath "%BUILD_TMP%\dist" ^
    --specpath "%BUILD_TMP%" ^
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
    echo [ERROR] Fallo durante la compilacion de GorkIA.exe.
    pause
    exit /b 1
)

copy /y "%BUILD_TMP%\dist\GorkIA.exe" "%~dp0GorkIA.exe" >nul
rmdir /s /q "%BUILD_TMP%"

echo.
echo [OK] GorkIA.exe creado directamente en esta carpeta:
echo      %~dp0GorkIA.exe
echo Ya se puede abrir con doble clic sin necesidad de instalar nada en ningún PC Windows.
pause
endlocal

