@echo off
setlocal enabledelayedexpansion
chcp 65001 >nul

set "LAUNCH_DIR=%~dp0"

REM 1. Si GorkIA.exe ya esta dentro de "PARA LANZAR GORKIA", abrirlo directamente
if exist "%LAUNCH_DIR%GorkIA.exe" (
    start "" "%LAUNCH_DIR%GorkIA.exe"
    exit /b 0
)

REM 2. Si GorkIA.exe esta en la carpeta superior, abrirlo directamente
if exist "%LAUNCH_DIR%..\GorkIA.exe" (
    start "" "%LAUNCH_DIR%..\GorkIA.exe"
    exit /b 0
)

REM 3. Si aun no hay .exe, usar el lanzador automatico de la carpeta principal
cd /d "%LAUNCH_DIR%.."
call Iniciar_GorkIA_Windows.bat
exit /b 0

