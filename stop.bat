@echo off
cd /d "%~dp0"
echo Stopping C2-07 Utility Ontology Engine services...
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0stop.ps1"
