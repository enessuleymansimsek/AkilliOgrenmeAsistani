@echo off
cd /d "%~dp0"

echo Gerekli Python paketleri yukleniyor...
echo.

where py >nul 2>nul
if %errorlevel%==0 (
    py -3 -m pip install --upgrade pip
    py -3 -m pip install -r requirements.txt
) else (
    python -m pip install --upgrade pip
    python -m pip install -r requirements.txt
)

echo.
echo Kurulum tamamlandi. Programi acmak icin baslat.bat dosyasina cift tiklayabilirsin.
pause
