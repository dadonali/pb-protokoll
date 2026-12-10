@echo off
rem Peters+Bey Pruefprotokoll - eigenstaendige .exe bauen (einmalig auf einem Windows-PC mit Python 3.11/3.12)
cd /d "%~dp0"
if not exist .venv-build (
  py -3 -m venv .venv-build || (echo Python 3 nicht gefunden. Bitte von python.org installieren. & pause & exit /b 1)
)
.venv-build\Scripts\python -m pip install --upgrade pip
.venv-build\Scripts\python -m pip install -r requirements.txt pyinstaller
.venv-build\Scripts\pyinstaller --noconfirm --clean --windowed --name PB_Protokoll --icon assets/pb.ico --add-data "assets;assets" app.py
if errorlevel 1 (echo Build fehlgeschlagen. & pause & exit /b 1)
copy /Y lampentypen.yaml dist\PB_Protokoll\
copy /Y einstellungen.yaml dist\PB_Protokoll\
copy /Y LIESMICH.txt dist\PB_Protokoll\
echo.
echo Fertig: dist\PB_Protokoll\PB_Protokoll.exe
echo Den ganzen Ordner dist\PB_Protokoll auf den Messplatz-PC kopieren.
pause
