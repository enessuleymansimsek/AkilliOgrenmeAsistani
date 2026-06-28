@echo off
cd /d "%~dp0"

where py >nul 2>nul
if %errorlevel%==0 (
    py -3 web_asistan.py
) else (
    python web_asistan.py
)

if errorlevel 1 (
    echo.
    echo Web surumu baslatilamadi.
    echo Once kurulum.bat dosyasini calistir.
    echo.
    pause
)
