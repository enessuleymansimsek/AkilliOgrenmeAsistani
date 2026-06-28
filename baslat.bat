@echo off
cd /d "%~dp0"

where py >nul 2>nul
if %errorlevel%==0 (
    py -3 asistan.py
) else (
    python asistan.py
)

if errorlevel 1 (
    echo.
    echo Program baslatilamadi.
    echo Once kurulum.bat dosyasini calistir veya su komutu kullan:
    echo pip install -r requirements.txt
    echo.
    pause
)
