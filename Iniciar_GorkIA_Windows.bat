@echo off
setlocal enabledelayedexpansion
chcp 65001 >nul

REM Cambia automaticamente a la carpeta donde esta este archivo (Google Drive o disco local)
cd /d "%~dp0"

REM 1. Si ya existe el ejecutable compilado GorkIA.exe en esta carpeta, abrirlo directamente
if exist "GorkIA.exe" (
    start "" "GorkIA.exe"
    exit /b 0
)

REM 2. Entorno virtual fuera de Google Drive (en la carpeta del usuario de Windows)
set "VENV_DIR=%USERPROFILE%\gorkia-venv"

if exist "%VENV_DIR%\Scripts\pythonw.exe" goto :CHECK_DEPS

echo ====================================================================
echo   Preparando GorkIA en este PC Windows por primera vez...
echo   (Solo tarda 1-2 minutos la primera vez; despues abre al instante)
echo ====================================================================
echo.

set "PY_CMD="
where py >nul 2>&1 && py -3 -c "import sys; raise SystemExit(0 if sys.version_info >= (3,11) else 1)" >nul 2>&1 && set "PY_CMD=py -3"
if not defined PY_CMD (
    where python >nul 2>&1 && python -c "import sys; raise SystemExit(0 if sys.version_info >= (3,11) else 1)" >nul 2>&1 && set "PY_CMD=python"
)
if not defined PY_CMD (
    for %%V in (314 313 312 311) do (
        if exist "%LocalAppData%\Programs\Python\Python%%V\python.exe" (
            set "PY_CMD="%LocalAppData%\Programs\Python\Python%%V\python.exe""
        )
    )
)

REM Si no tiene Python instalado, instalarlo automaticamente con winget (incluido en Windows 10/11)
if not defined PY_CMD (
    where winget >nul 2>&1
    if not errorlevel 1 (
        echo Python no detectado. Instalando Python 3.12 automaticamente...
        winget install -e --id Python.Python.3.12 --scope user --accept-package-agreements --accept-source-agreements
        if exist "%LocalAppData%\Programs\Python\Python312\python.exe" (
            set "PY_CMD="%LocalAppData%\Programs\Python\Python312\python.exe""
        )
    )
)

if not defined PY_CMD (
    echo [AVISO] No se encontro Python 3.11+ en este ordenador Windows.
    echo Descargalo gratis en 1 minuto desde https://www.python.org/downloads/
    echo (Marca la casilla "Add Python to PATH" al instalarlo y vuelve a hacer doble clic aqui).
    pause
    exit /b 1
)

echo Creando entorno local en "%VENV_DIR%" (fuera de Google Drive)...
%PY_CMD% -m venv "%VENV_DIR%"
if errorlevel 1 (
    echo [ERROR] No se pudo crear el entorno virtual.
    pause
    exit /b 1
)

echo Instalando librerias ligeras de GorkIA...
"%VENV_DIR%\Scripts\pip.exe" install --upgrade pip
"%VENV_DIR%\Scripts\pip.exe" install -r requirements.txt
if errorlevel 1 (
    echo [ERROR] Fallo instalando dependencias. Verifica tu conexion a Internet.
    pause
    exit /b 1
)

:CHECK_DEPS
"%VENV_DIR%\Scripts\python.exe" -c "import PySide6, httpx, pypdf, markdown, youtube_transcript_api, edge_tts" >nul 2>&1
if errorlevel 1 (
    echo Actualizando componentes nuevos de GorkIA...
    "%VENV_DIR%\Scripts\pip.exe" install -r requirements.txt
)

start "" "%VENV_DIR%\Scripts\pythonw.exe" main.py
exit /b 0

