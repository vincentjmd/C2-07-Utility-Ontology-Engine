@echo off
cd /d "%~dp0"
echo ==========================================================
echo   C2-07 Utility Ontology Engine - Environment Setup
echo ==========================================================
echo.
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0setup.ps1" %*
set "SETUP_EXIT=%ERRORLEVEL%"
echo.
if "%~1"=="" (
    echo Setup process finished with exit code %SETUP_EXIT%. Press any key to close this window.
    pause >nul
)
exit /b %SETUP_EXIT%
