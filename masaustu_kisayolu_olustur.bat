@echo off
cd /d "%~dp0"
powershell -ExecutionPolicy Bypass -File "%~dp0MasaustuKisayoluOlustur.ps1"
echo.
pause
