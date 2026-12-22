@echo off
cd /d "%~dp0"
if not exist .venv\Scripts\pythonw.exe (
  echo First start: installing what the app needs...
  py -3.11 -m venv .venv || (pause & exit /b 1)
  .venv\Scripts\python.exe -m pip install -r requirements.txt || (pause & exit /b 1)
)
start "" .venv\Scripts\pythonw.exe main.py %*
