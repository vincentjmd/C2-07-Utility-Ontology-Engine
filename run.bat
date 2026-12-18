@echo off
cd /d "%~dp0"
echo Starting C2-07 Utility Ontology Engine...
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0start.ps1"
