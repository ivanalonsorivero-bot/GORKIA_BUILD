@echo off
setlocal enabledelayedexpansion
chcp 65001 >nul

set "LAUNCH_DIR=%~dp0"
cd /d "%LAUNCH_DIR%.."

call Generar_EXE_en_Windows.bat
if exist "GorkIA.exe" (
    move /y "GorkIA.exe" "%LAUNCH_DIR%GorkIA.exe" >nul
    echo.
    echo [OK] GorkIA.exe guardado limpiamente dentro de "PARA LANZAR GORKIA\GorkIA.exe"
    pause
)
endlocal

