@echo off
rem Peters+Bey Pruefprotokoll - direkt mit Python starten (ohne .exe)
cd /d "%~dp0"
if not exist .venv (
  echo Erster Start: Python-Umgebung wird eingerichtet ...
  py -3 -m venv .venv || (echo Python 3 nicht gefunden. Bitte von python.org installieren. & pause & exit /b 1)
  .venv\Scripts\python -m pip install --upgrade pip
  .venv\Scripts\python -m pip install -r requirements.txt
)
start "" .venv\Scripts\pythonw app.py
